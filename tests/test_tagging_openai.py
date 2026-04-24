import json

import pytest

from core.config import OPENAI_MODEL
from core.schema import CMSDocumentClassification
from core.services.tagging_openai import OpenAITaggingService


# ── _classification_schema ────────────────────────────────────────


class TestClassificationSchema:

    def test_has_required_and_additional_properties(self):
        schema = OpenAITaggingService._classification_schema()
        assert isinstance(schema, dict)
        assert "required" in schema
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"].keys())


# ── _build_record ─────────────────────────────────────────────────


class TestBuildRecord:

    def test_structure(self):
        raw = OpenAITaggingService._build_record("Test doc text", "00000001")
        record = json.loads(raw)

        assert record["custom_id"] == "00000001"
        assert record["method"] == "POST"
        assert record["url"] == "/v1/responses"

        body = record["body"]
        assert body["model"] == OPENAI_MODEL
        assert len(body["input"]) == 2
        assert body["input"][0]["role"] == "system"
        assert body["input"][1]["role"] == "user"
        assert "Test doc text" in body["input"][1]["content"]
        assert body["text"]["format"]["type"] == "json_schema"
        assert body["text"]["format"]["strict"] is True


# ── _build_batch_payload ──────────────────────────────────────────


class TestBuildBatchPayload:

    def test_returns_bytes(self):
        payload = OpenAITaggingService._build_batch_payload(["doc one", "doc two", "doc three"], ["1", "2", "3"])
        assert isinstance(payload, bytes)

    def test_correct_line_count(self):
        texts = ["alpha", "beta"]
        payload = OpenAITaggingService._build_batch_payload(texts, ["1", "2"])
        lines = payload.decode("utf-8").strip().split("\n")
        assert len(lines) == 2

    def test_sequential_ids(self):
        texts = ["a", "b", "c"]
        payload = OpenAITaggingService._build_batch_payload(texts, ["00000001", "00000002", "00000003"])
        lines = payload.decode("utf-8").strip().split("\n")
        ids = [json.loads(line)["custom_id"] for line in lines]
        assert ids == ["00000001", "00000002", "00000003"]


# ── _extract_and_validate ─────────────────────────────────────────


def _make_batch_record(status_code: int, text: str) -> dict:
    return {
        "custom_id": "00000001",
        "response": {
            "status_code": status_code,
            "body": {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": text,
                            }
                        ],
                    }
                ]
            },
        },
    }


class TestExtractAndValidate:

    def test_success(self):
        valid_data = {
            "content_domain": "product_underwriting",
            "document_type": "policy_wordings",
            "insurer": "Test Insurer",
            "policy_id": "POL-001",
            "key_phrases": ["health", "policy"],
            "user_query_intents": ["What does my health policy cover?"],
        }
        record = _make_batch_record(200, json.dumps(valid_data))
        result = OpenAITaggingService._extract_and_validate(record)
        assert isinstance(result, CMSDocumentClassification)
        assert result.content_domain.value == "product_underwriting"

    def test_bad_status_code(self):
        record = _make_batch_record(500, "{}")
        result = OpenAITaggingService._extract_and_validate(record)
        assert result is None

    def test_invalid_json(self):
        record = _make_batch_record(200, "not valid json {{{")
        result = OpenAITaggingService._extract_and_validate(record)
        assert result is None

    def test_schema_validation_failure(self):
        record = _make_batch_record(200, json.dumps({"junk_field": "whatever"}))
        result = OpenAITaggingService._extract_and_validate(record)
        assert result is None


# ── tag_document (real OpenAI call) ──────────────────────────


@pytest.mark.asyncio
@pytest.mark.llm
class TestTagDocumentReal:

    async def test_returns_classification(self):
        service = OpenAITaggingService()
        doc_text = (
            "HDFC ERGO Health Insurance Policy Wordings\n\n"
            "This policy provides comprehensive health coverage for individuals and families. "
            "The base sum insured is INR 5,00,000 per annum. Coverage includes hospitalization, "
            "pre and post hospitalization expenses, and day-care procedures. "
            "A waiting period of 30 days applies from the policy start date."
        )
        result = await service.tag_document(doc_text)
        assert result is not None
        assert isinstance(result, CMSDocumentClassification)
        assert result.content_domain is not None
        assert result.document_type is not None
