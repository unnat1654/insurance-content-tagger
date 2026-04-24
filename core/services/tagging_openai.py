import io
import json
from typing import List, Optional, cast

from core.config import OPENAI_MODEL, OPENAI_WEBHOOK_SECRET
from core.schema import BatchRecord, BatchRecordStatus, BatchResponse, BatchStatus, CMSDocumentClassification
from openai import AsyncOpenAI, InvalidWebhookSignatureError, OpenAI, OpenAIError
from openai.types.responses.response_output_message import ResponseOutputMessage
from pydantic import ValidationError


class OpenAITaggingService:
    def __init__(self) -> None:
        self._client = AsyncOpenAI()
        self._webhook_client = OpenAI(webhook_secret=OPENAI_WEBHOOK_SECRET) if OPENAI_WEBHOOK_SECRET else None

    # ── Public API ────────────────────────────────────────────────

    async def submit_batch(self, doc_texts: List[str], doc_ids: List[str]) -> str:
        """Build a JSONL batch payload from *doc_texts*, upload it to OpenAI,
        create a batch request, and return the batch ID."""
        payload = self._build_batch_payload(doc_texts, doc_ids)
        file_id = await self._upload_file(payload)
        return await self._create_batch(file_id)

    async def get_batch_results(self, batch_id: str) -> BatchResponse:
        batch = await self._client.batches.retrieve(batch_id)
        if batch.status != BatchStatus.COMPLETED:
            return BatchResponse(
                batch_status=BatchStatus(batch.status),
                records=None,
            )

        records: List[BatchRecord] = []

        if batch.output_file_id:
            async for record in self._iter_batch_output(batch.output_file_id):
                custom_id = record.get("custom_id")
                if not custom_id:
                    continue

                data = self._extract_and_validate(record)
                if data is None:
                    records.append(
                        BatchRecord(
                            custom_id=custom_id,
                            status=BatchRecordStatus.EMPTY,
                            tags=None,
                        )
                    )
                else:
                    records.append(
                        BatchRecord(
                            custom_id=custom_id,
                            status=BatchRecordStatus.SUCCESS,
                            tags=data,
                        )
                    )

        if batch.error_file_id:
            async for record in self._iter_batch_output(batch.error_file_id):
                custom_id = record.get("custom_id")
                if not custom_id:
                    continue

                records.append(
                    BatchRecord(
                        custom_id=custom_id,
                        status=BatchRecordStatus.ERROR,
                        tags=None,
                    )
                )

        return BatchResponse(
            batch_status=BatchStatus.COMPLETED,
            records=records,
        )

    async def cancel_batch(self, batch_id: str) -> BatchStatus:
        try:
            batch = await self._client.batches.cancel(batch_id)
            return BatchStatus(batch.status)
        except OpenAIError:
            batch = await self._client.batches.retrieve(batch_id)
            bs = BatchStatus(batch.status)
            if bs in {BatchStatus.COMPLETED, BatchStatus.EXPIRED, BatchStatus.FAILED}:
                return BatchStatus.CANCELLED
            raise

    def parse_webhook_event(
        self,
        body: bytes,
        headers: dict,
    ) -> Optional[str]:
        """Verify webhook signature, filter for batch.completed, extract batch_id.

        Returns (batch_id, None) on success.
        Returns (None, response_dict) if the event should be ignored.
        Raises ValueError on signature / payload errors.
        """
        event = None
        unwrap_error = None

        if self._webhook_client is not None:
            try:
                event = self._webhook_client.webhooks.unwrap(body, headers)
            except (InvalidWebhookSignatureError, ValueError) as e:
                unwrap_error = e

        if event is None:
            try:
                event = json.loads(body)
            except Exception as e:
                if unwrap_error:
                    raise ValueError(f"Invalid or missing webhook signature: {unwrap_error}")
                raise ValueError(f"Failed to parse JSON body: {e}")

        event_type = event.type if hasattr(event, "type") else event.get("type")
        if event_type != "batch.completed":
            print(f"Received irrelevant event type: {event_type}")
            return None

        event_data = event.data if hasattr(event, "data") else event.get("data", {})
        batch_id = event_data.id if hasattr(event_data, "id") else event_data.get("id")
        if not batch_id:
            if unwrap_error:
                raise ValueError(f"Invalid or missing webhook signature: {unwrap_error}")
            raise ValueError("Missing batch_id in event data")

        return batch_id

    async def tag_document(self, doc_text: str) -> CMSDocumentClassification | None:
        try:
            res = await self._client.responses.create(
                model=OPENAI_MODEL,
                input=[
                    {"role": "system", "content": self._sys_prompt()},
                    {"role": "user", "content": self._doc_prompt(doc_text)},
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": CMSDocumentClassification.__name__,
                        "schema": self._classification_schema(),
                        "strict": True,
                    }
                },
            )
        except OpenAIError as e:
            raise RuntimeError("OpenAI sync tagging failed") from e

        output_items = cast(list[ResponseOutputMessage], res.output)
        for item in output_items:
            if item.type != "message":
                continue
            for content in item.content:
                if content.type != "output_text":
                    continue
                try:
                    raw = json.loads(content.text)
                    return CMSDocumentClassification.model_validate(raw)
                except (json.JSONDecodeError, ValidationError):
                    return None

        return None

    # ── Internal: batch pipeline steps ────────────────────────────

    @classmethod
    def _build_batch_payload(cls, doc_texts: List[str], doc_ids: List[str]) -> bytes:
        lines: list[str] = []
        for doc_text, doc_id in zip(doc_texts, doc_ids):
            lines.append(cls._build_record(doc_text, doc_id))
        return "\n".join(lines).encode("utf-8")

    async def _upload_file(self, payload: bytes) -> str:
        try:
            file_obj = await self._client.files.create(
                file=io.BytesIO(payload),
                purpose="batch",
            )
        except OpenAIError as e:
            raise RuntimeError("OpenAI file upload failed") from e

        if file_obj.status == "error":
            raise RuntimeError(f"OpenAI rejected file upload: {file_obj}")

        return file_obj.id

    async def _create_batch(self, file_id: str) -> str:
        try:
            batch_res = await self._client.batches.create(
                input_file_id=file_id,
                endpoint="/v1/responses",
                completion_window="24h",
            )
            return batch_res.id
        except Exception as e:
            raise RuntimeError(f"Failed to create batch for file {file_id}") from e

    async def _iter_batch_output(self, file_id: str):
        """Stream OpenAI batch output JSONL line by line."""
        stream = await self._client.files.content(file_id)
        for line in stream.iter_lines():
            if not line:
                continue
            yield json.loads(line)

    # ── Internal: shared helpers ──────────────────────────────────

    @staticmethod
    def _classification_schema() -> dict:
        schema = CMSDocumentClassification.model_json_schema()
        # _v is an internal version stamp, not for the LLM to generate
        schema["properties"].pop("_v", None)
        schema["required"] = list(schema["properties"].keys())
        schema["additionalProperties"] = False
        return schema

    @staticmethod
    def _build_record(doc_text: str, doc_id: str) -> str:
        record = {
            "custom_id": doc_id,
            "method": "POST",
            "url": "/v1/responses",
            "body": {
                "model": OPENAI_MODEL,
                "input": [
                    {
                        "role": "system",
                        "content": OpenAITaggingService._sys_prompt(),
                    },
                    {
                        "role": "user",
                        "content": OpenAITaggingService._doc_prompt(doc_text),
                    },
                ],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": CMSDocumentClassification.__name__,
                        "schema": OpenAITaggingService._classification_schema(),
                        "strict": True,
                    }
                },
            },
        }
        return json.dumps(record, ensure_ascii=False)

    @staticmethod
    def _extract_and_validate(batch_record: dict) -> CMSDocumentClassification | None:
        response = batch_record.get("response", {})
        if response.get("status_code") != 200:
            return None

        outputs = response.get("body", {}).get("output", [])

        for item in outputs:
            if item.get("type") != "message":
                continue

            for content in item.get("content", []):
                if content.get("type") != "output_text":
                    continue

                try:
                    raw = json.loads(content["text"])
                    return CMSDocumentClassification.model_validate(raw)
                except (json.JSONDecodeError, ValidationError):
                    return None

        return None

    # ── Internal: prompts ─────────────────────────────────────────

    @staticmethod
    def _sys_prompt() -> str:
        return """SYSTEM ROLE:
You are an insurance content classification system.

TASK:
Classify the given document into a CMS taxonomy.

IMPORTANT RULES:
1. content_domain answers: WHY does this content exist in the business?
2. document_type answers: WHAT kind of document or content format is this?
3. Other fields are OPTIONAL. Populate them, if you are confident.
4. Do NOT invent information not present in the document.
5. Output MUST strictly conform to the provided JSON schema.

content_domain DEFINITIONS:
- marketing_acquisition: content meant to attract or acquire customers
- sales_enablement: content meant to help agents, brokers, or partners sell
- customer_experience_servicing: content meant to help existing customers service policies or claims
- product_underwriting: content defining coverage, exclusions, pricing, or underwriting rules
- legal_compliance_regulatory: content required for legal or regulatory compliance
- corporate_investor: company-level or investor-related content
- technology_platform: API, integration, or platform documentation

OPTIONAL FIELD DEFINITIONS (populate ONLY if clearly evident from the document):

- line_of_business: The primary insurance line this document belongs to (e.g., life, health, motor).
- product_category: The main insurance product category being described or governed by the document.
- coverage_type: The types of coverage aspects discussed in the document, such as base cover, add-ons, exclusions, or waiting periods.
- customer_segment: The customer group(s) the document is intended for, such as individual, family, corporate, or senior citizens.
- distribution_channel: The sales or distribution channel(s) through which this document or product is applicable.
- content_lifecycle: The lifecycle stage of the content (e.g., draft, published, archived) if explicitly stated.
- country: The country in which this document or product is applicable.
- state: The state or regional jurisdiction within a country where the document applies.
- regulator: The regulatory authority governing this document, if explicitly mentioned.
- irdai_number: The IRDAI (Insurance Regulatory and Development Authority of India) registration number, if explicitly mentioned.
- effective_date: The date from which the document or policy terms become effective.
- expiry_date: The date after which the document or policy terms are no longer valid.
- version: The version number or revision identifier of the document.
- language: The language in which the document content is written.
- region: The geographic or market region the document targets, if stated.
- currency: The currency referenced in the document for premiums, benefits, or limits.
- insurer: Name of the insurance company issuing the document.
- policy_id: Policy number or policy identifier if explicitly present.
- key_phrases: Important phrases explicitly mentioned in the document.
- user_query_intents: Multiple Realistic user search queries this document can answer
(Use the closest matching value from the enum list when applicable.)
"""

    @staticmethod
    def _doc_prompt(document: str) -> str:
        return f"""
Extract structured metadata from the following document:

{document}
"""


# ── Module-level singleton ────────────────────────────────────────

_service: OpenAITaggingService | None = None


def init_openai_tagging_service() -> OpenAITaggingService:
    global _service
    _service = OpenAITaggingService()
    return _service


def get_openai_tagging_service() -> OpenAITaggingService:
    assert _service is not None, "OpenAITaggingService not initialized – call init_openai_tagging_service() first"
    return _service
