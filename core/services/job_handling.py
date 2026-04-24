import io
from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from core.db import get_db
from core.models.jobs import DocStatus, JobStatus, TaggerDoc, TaggerJob
from core.schema import BatchRecord, BatchRecordStatus
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from pymongo import ReturnDocument, UpdateOne
from pymongo.asynchronous.collection import AsyncCollection


class JobHandlingService:
    # ── Helpers ────────────────────────────────────────────────────

    @staticmethod
    def _jobs() -> AsyncCollection:
        return TaggerJob.get_pymongo_collection()

    @staticmethod
    def _docs() -> AsyncCollection:
        return TaggerDoc.get_pymongo_collection()

    @staticmethod
    def _fs() -> AsyncIOMotorGridFSBucket:
        return AsyncIOMotorGridFSBucket(get_db())

    @staticmethod
    def _oid(id_str: str) -> ObjectId:
        return ObjectId(id_str)

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    async def _delete_gridfs_file(self, file_id: Optional[str]) -> None:
        """Delete a GridFS file by its id string. No-op if file_id is None."""
        if not file_id:
            return
        try:
            await self._fs().delete(ObjectId(file_id))
        except Exception:
            pass  # file may already have been deleted

    # Keep old name as alias for backwards compat
    async def _delete_input_blob(self, blob_id: Optional[str]) -> None:
        await self._delete_gridfs_file(blob_id)

    # ── API Methods ────────────────────────────────────────────────

    async def create_job(self, input_blob: bytes) -> str:
        """Create a new TaggerJob with PENDING status and return its id."""
        file_id = await self._fs().upload_from_stream("input_blob", input_blob)
        job = TaggerJob(
            status=JobStatus.PENDING,
            input_blob_id=str(file_id),
        )
        await job.insert()
        return str(job.id)

    async def download_input_blob(self, blob_id: str) -> bytes:
        """Download a blob from GridFS by its id string."""
        buf = io.BytesIO()
        await self._fs().download_to_stream(ObjectId(blob_id), buf)
        return buf.getvalue()

    async def download_file_content(self, file_content_id: str) -> bytes:
        """Download a doc's raw file content from GridFS."""
        buf = io.BytesIO()
        await self._fs().download_to_stream(ObjectId(file_content_id), buf)
        return buf.getvalue()

    async def get_batch_id_if_submitted(self, job_id: str) -> Optional[str]:
        """Return the batch_id if the job is in BATCH_SUBMITTED status, else None.

        Raises ValueError if job not found.
        """
        doc = await self._jobs().find_one(
            {"_id": self._oid(job_id)},
            projection={"status": 1, "batch_id": 1},
        )

        if doc is None:
            raise ValueError(f"Job '{job_id}' not found")

        if JobStatus(doc["status"]) == JobStatus.BATCH_SUBMITTED:
            return doc.get("batch_id")

        return None

    async def cancel_job(self, job_id: str) -> None:
        """Cancel a job, delete all its docs, and clean up GridFS blobs."""
        oid = self._oid(job_id)
        now = self._now()

        # Fetch the blob id before updating so we can delete it from GridFS
        job = await self._jobs().find_one({"_id": oid}, projection={"input_blob_id": 1})
        if job is None:
            raise ValueError(f"Job '{job_id}' not found")

        await self._delete_input_blob(job.get("input_blob_id"))

        await self._jobs().update_one(
            {"_id": oid},
            {
                "$set": {
                    "status": JobStatus.CANCELLED.value,
                    "input_blob_id": None,
                    "retries_left": 0,
                    "updated_at": now,
                }
            },
        )

        # Delete GridFS blobs for docs that are about to be cancelled
        _cancellable = {"$in": [DocStatus.PENDING.value, DocStatus.PROCESSING.value]}
        doc_cursor = self._docs().find(
            {"job_id": job_id, "status": _cancellable},
            projection={"file_content_id": 1},
        )
        async for d in doc_cursor:
            await self._delete_gridfs_file(d.get("file_content_id"))

        await self._docs().update_many(
            {"job_id": job_id, "status": _cancellable},
            {"$set": {"status": DocStatus.CANCELLED.value, "retries_left": 0, "file_content_id": None}},
        )

    async def get_job_tags(self, job_id: str) -> dict:
        """Fetch job status and — if completed — doc results."""
        job = await self._jobs().find_one(
            {"_id": self._oid(job_id)},
            projection={"status": 1, "batch_id": 1},
        )

        if job is None:
            raise ValueError(f"Job '{job_id}' not found")

        status = JobStatus(job["status"])

        _PROCESSING_STATUSES = {
            JobStatus.PENDING,
            JobStatus.PROCESSING,
            JobStatus.BATCH_STAGED,
        }

        if status in _PROCESSING_STATUSES:
            return {"status": JobStatus.PROCESSING}

        if status == JobStatus.BATCH_SUBMITTED:
            return {"status": JobStatus.BATCH_SUBMITTED, "batch_id": job.get("batch_id")}

        if status in {JobStatus.CANCELLED, JobStatus.FAILED}:
            return {"status": status}

        # COMPLETED
        docs: list[dict] = []
        cursor = self._docs().find(
            {"job_id": job_id},
            projection={"ref_id": 1, "status": 1, "tags": 1},
        )
        async for d in cursor:
            docs.append(
                {
                    "ref_id": d["ref_id"],
                    "doc_status": d["status"],
                    "tags": d.get("tags"),
                }
            )

        return {"status": JobStatus.COMPLETED, "docs": docs}

    async def save_job_tags(
        self,
        job_id: str,
        records: list[BatchRecord],
    ) -> None:
        """Cache OpenAI batch results into docs and mark job COMPLETED."""
        now = self._now()
        results_map: dict[str, BatchRecord] = {r.custom_id: r for r in records}

        cursor = self._docs().find(
            {"job_id": job_id},
            projection={"ref_id": 1, "status": 1},
        )

        async for d in cursor:
            ref_id: str = d["ref_id"]
            record = results_map.get(ref_id)

            if record and record.status == BatchRecordStatus.SUCCESS:
                await self._docs().update_one(
                    {"_id": d["_id"]},
                    {
                        "$set": {
                            "status": DocStatus.TAGGED.value,
                            "tags": record.tags.model_dump(by_alias=True) if record.tags else None,
                        }
                    },
                )
            elif d["status"] != DocStatus.TAGGED.value:
                await self._docs().update_one(
                    {"_id": d["_id"]},
                    {"$set": {"status": DocStatus.FAILED.value}},
                )

        await self._jobs().update_one(
            {"_id": self._oid(job_id)},
            {
                "$set": {
                    "status": JobStatus.COMPLETED.value,
                    "updated_at": now,
                }
            },
        )

    async def get_saved_job_tags(self, job_id: str) -> list[BatchRecord]:
        """Return all docs from a completed job as BatchRecords."""
        records: list[BatchRecord] = []
        cursor = self._docs().find(
            {"job_id": job_id},
            projection={"ref_id": 1, "status": 1, "tags": 1},
        )
        async for d in cursor:
            if d["status"] == DocStatus.TAGGED.value:
                records.append(
                    BatchRecord(
                        custom_id=d["ref_id"],
                        status=BatchRecordStatus.SUCCESS,
                        tags=d.get("tags"),
                    )
                )
            else:
                records.append(
                    BatchRecord(
                        custom_id=d["ref_id"],
                        status=BatchRecordStatus.ERROR,
                        tags=None,
                    )
                )

        return records

    async def get_job_by_batch_id(self, batch_id: str) -> dict:
        """Find a BATCH_SUBMITTED job by its OpenAI batch_id.
        Returns the job dict.  Raises ValueError if not found or not in
        BATCH_SUBMITTED status.
        """
        job = await self._jobs().find_one(
            {
                "batch_id": batch_id,
                "status": JobStatus.BATCH_SUBMITTED.value,
            },
            projection={"_id": 1, "status": 1, "batch_id": 1},
        )
        if job is None:
            raise ValueError(f"No BATCH_SUBMITTED job found for batch_id '{batch_id}'")
        return job

    # ── Worker Methods ─────────────────────────────────────────────

    async def upload_staged_batch(self, worker_id: str) -> Optional[dict]:
        """Find a BATCH_STAGED job with docs_remaining <= 0 and lease it.
        Returns the job dict or None."""
        now = self._now()
        return await self._jobs().find_one_and_update(
            {"status": JobStatus.BATCH_STAGED.value, "docs_remaining": {"$lte": 0}},
            {
                "$set": {
                    "status": JobStatus.BATCH_UPLOADING.value,
                    "worker_id": worker_id,
                    "leased_at": now,
                    "updated_at": now,
                },
                "$inc": {"job_submit_retries_left": -1},
            },
            return_document=ReturnDocument.AFTER,
        )

    async def fail_expired_jobs(self, lease_expiry: datetime):
        """Mark no-retry jobs as FAILED.
        Includes PENDING/PROCESSING with retries_left=0,
        and BATCH_STAGED/BATCH_UPLOADING with job_submit_retries_left=0.
        Returns count of jobs marked."""
        match_filter = {
            "$or": [
                # Case 1: Processing retries exhausted
                {
                    "retries_left": {"$lte": 0},
                    "$or": [
                        {"status": JobStatus.PENDING.value},
                        {
                            "status": JobStatus.PROCESSING.value,
                            "leased_at": {"$lt": lease_expiry},
                        },
                    ],
                },
                # Case 2: Batch submission retries exhausted
                {
                    "job_submit_retries_left": {"$lte": 0},
                    "$or": [
                        {"status": JobStatus.BATCH_STAGED.value},
                        {
                            "status": JobStatus.BATCH_UPLOADING.value,
                            "leased_at": {"$lt": lease_expiry},
                        },
                    ],
                },
            ]
        }

        # Delete GridFS blobs for jobs that are about to be failed
        cursor = self._jobs().find(match_filter, projection={"input_blob_id": 1})
        async for job in cursor:
            await self._delete_input_blob(job.get("input_blob_id"))

        result = await self._jobs().update_many(
            match_filter,
            {"$set": {"status": JobStatus.FAILED.value, "updated_at": self._now(), "input_blob_id": None}},
        )
        return result.modified_count

    async def fail_expired_docs(self, lease_expiry: datetime) -> None:
        """Fail no-retry docs and decrement docs_remaining per parent job."""
        match_filter = {
            "retries_left": 0,
            "$or": [
                {"status": DocStatus.PENDING.value},
                {
                    "status": DocStatus.PROCESSING.value,
                    "leased_at": {"$lt": lease_expiry},
                },
            ],
        }

        counts_list = (
            await self._docs()
            .aggregate(
                [
                    {"$match": match_filter},
                    {"$group": {"_id": "$job_id", "count": {"$sum": 1}}},
                ]
            )
            .to_list(length=None)
        )

        if not counts_list:
            return

        await self._jobs().bulk_write(
            [
                UpdateOne(
                    {"_id": self._oid(item["_id"])},
                    {"$inc": {"docs_remaining": -item["count"]}},
                )
                for item in counts_list
            ],
            ordered=False,
        )

        # Delete GridFS blobs for docs that are about to be failed
        cursor = self._docs().find(match_filter, projection={"file_content_id": 1})
        async for doc in cursor:
            await self._delete_gridfs_file(doc.get("file_content_id"))

        await self._docs().update_many(
            match_filter,
            {"$set": {"status": DocStatus.FAILED.value, "file_content_id": None}},
        )

    async def lease_pending_job(self, worker_id: str, lease_expiry: datetime) -> Optional[dict]:
        """Lease a PENDING job or re-lease an expired PROCESSING job with retries.
        Returns the job dict or None."""
        now = self._now()
        return await self._jobs().find_one_and_update(
            {
                "$or": [
                    {"status": JobStatus.PENDING.value},
                    {
                        "status": JobStatus.PROCESSING.value,
                        "leased_at": {"$lt": lease_expiry},
                        "retries_left": {"$gt": 0},
                    },
                ]
            },
            {
                "$set": {
                    "status": JobStatus.PROCESSING.value,
                    "worker_id": worker_id,
                    "leased_at": now,
                    "updated_at": now,
                },
                "$inc": {"retries_left": -1},
            },
            return_document=ReturnDocument.AFTER,
        )

    async def create_docs_for_job(
        self,
        job_id: str,
        docs_data: list[dict],
    ) -> list[ObjectId]:
        """Insert TaggerDoc records and update job to BATCH_STAGED.
        Each doc's file_content bytes are uploaded to GridFS; only the
        file_content_id reference is stored in the document.
        Returns list of inserted doc ObjectIds."""
        if not docs_data:
            doc_ids = []
        else:
            # Upload each doc's raw content to GridFS to stay within 16MB BSON limit
            for doc in docs_data:
                raw: bytes | None = doc.pop("file_content", None)
                if raw:
                    file_id = await self._fs().upload_from_stream("file_content", raw)
                    doc["file_content_id"] = str(file_id)
                else:
                    doc["file_content_id"] = None
            insert_result = await self._docs().insert_many(docs_data)
            doc_ids = insert_result.inserted_ids

        # Fetch and delete the GridFS blob now that docs have been extracted
        job = await self._jobs().find_one({"_id": self._oid(job_id)}, projection={"input_blob_id": 1})
        if job:
            await self._delete_input_blob(job.get("input_blob_id"))

        await self._jobs().update_one(
            {"_id": self._oid(job_id)},
            {
                "$set": {
                    "status": JobStatus.BATCH_STAGED.value,
                    "docs": [{"$ref": "tagger_docs", "$id": did} for did in doc_ids],
                    "docs_remaining": len(doc_ids),
                    "input_blob_id": None,
                    "updated_at": self._now(),
                }
            },
        )
        return doc_ids

    async def lease_pending_doc(self, worker_id: str, lease_expiry: datetime) -> Optional[dict]:
        """Lease a PENDING doc or re-lease an expired PROCESSING doc with retries.
        Downloads file_content from GridFS and injects it into the returned dict.
        Returns the doc dict (with 'file_content' bytes) or None."""
        now = self._now()
        doc = await self._docs().find_one_and_update(
            {
                "$or": [
                    {"status": DocStatus.PENDING.value},
                    {
                        "status": DocStatus.PROCESSING.value,
                        "leased_at": {"$lt": lease_expiry},
                        "retries_left": {"$gt": 0},
                    },
                ]
            },
            {
                "$set": {
                    "status": DocStatus.PROCESSING.value,
                    "worker_id": worker_id,
                    "leased_at": now,
                },
                "$inc": {"retries_left": -1},
            },
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return None
        # Hydrate file_content from GridFS so the worker has raw bytes
        file_content_id: str | None = doc.get("file_content_id")
        if file_content_id:
            doc["file_content"] = await self.download_file_content(file_content_id)
        else:
            doc["file_content"] = None
        return doc

    async def set_doc_parsed(self, doc_id: ObjectId, file_text: str) -> None:
        """Mark doc as PARSED with extracted text, clear GridFS file_content blob."""
        original_doc = await self._docs().find_one_and_update(
            {"_id": doc_id},
            {
                "$set": {
                    "file_text": file_text,
                    "status": DocStatus.PARSED.value,
                    "file_content_id": None,
                }
            },
            return_document=ReturnDocument.BEFORE,
        )

        if original_doc is None:
            return

        # Delete the GridFS blob now that text has been extracted
        await self._delete_gridfs_file(original_doc.get("file_content_id"))

        if original_doc["status"] == DocStatus.PROCESSING.value:
            await self._jobs().update_one(
                {"_id": self._oid(original_doc["job_id"])},
                {"$inc": {"docs_remaining": -1}},
            )

    async def get_parsed_doc_texts(self, job_id: str) -> tuple[list[str], list[str]]:
        """Return (doc_texts, doc_ref_ids) for all PARSED docs of a job."""
        cursor = self._docs().find(
            {"job_id": job_id, "status": DocStatus.PARSED.value},
            projection={"ref_id": 1, "file_text": 1},
        )
        doc_texts: list[str] = []
        doc_ids: list[str] = []
        async for d in cursor:
            if d.get("file_text"):
                doc_texts.append(d["file_text"])
                doc_ids.append(d["ref_id"])
        return doc_texts, doc_ids

    async def set_job_batch_submitted(self, job_id: ObjectId, batch_id: str) -> None:
        """Set job to BATCH_SUBMITTED with the OpenAI batch_id."""
        await self._jobs().update_one(
            {"_id": job_id},
            {
                "$set": {
                    "status": JobStatus.BATCH_SUBMITTED.value,
                    "batch_id": batch_id,
                    "updated_at": self._now(),
                }
            },
        )

    async def renew_doc_lease(self, doc_id: ObjectId, worker_id: str) -> bool:
        """Extend the lease on a PROCESSING doc.
        Returns False if doc is no longer PROCESSING (e.g. swept to FAILED)."""
        result = await self._docs().update_one(
            {"_id": doc_id, "status": DocStatus.PROCESSING.value, "worker_id": worker_id},
            {"$set": {"leased_at": self._now()}},
        )
        return result.modified_count == 1

    async def fail_doc(self, doc_id: ObjectId) -> None:
        """Explicitly fail a doc (e.g. on processing timeout) and decrement
        docs_remaining on the parent job. No-op if doc is not PROCESSING."""
        original = await self._docs().find_one_and_update(
            {"_id": doc_id, "status": DocStatus.PROCESSING.value},
            {"$set": {"status": DocStatus.FAILED.value, "file_content_id": None}},
            return_document=ReturnDocument.BEFORE,
        )
        if original is None:
            return

        await self._delete_gridfs_file(original.get("file_content_id"))

        await self._jobs().update_one(
            {"_id": self._oid(original["job_id"])},
            {"$inc": {"docs_remaining": -1}},
        )


# ── Module-level singleton ────────────────────────────────────────

_service: JobHandlingService | None = None


def init_job_handling_service() -> JobHandlingService:
    global _service
    _service = JobHandlingService()
    return _service


def get_job_handling_service() -> JobHandlingService:
    assert _service is not None, "JobHandlingService not initialized – call init_job_handling_service() first"
    return _service


async def handle_worker_shutdown(worker_id: str, task: str) -> None:
    """Roll back in-flight work so another worker can retry it.

    Called from the SIGTERM handler with the worker's current task string
    (one of the WorkerTask enum values).
    """
    import logging

    svc = get_job_handling_service()

    if task in ("IDLE", "FAILING_EXPIRED_TASKS"):
        logging.info(f"Worker {worker_id} shutdown: task={task}, nothing to roll back.")
        return

    if task == "JOB_STAGING":
        result = await svc._jobs().update_one(
            {"worker_id": worker_id, "status": JobStatus.PROCESSING.value},
            {
                "$set": {
                    "status": JobStatus.PENDING.value,
                    "worker_id": None,
                    "leased_at": None,
                    "updated_at": svc._now(),
                },
                "$inc": {"retries_left": 1},
            },
        )
        logging.info(f"Worker {worker_id} shutdown: rolled back {result.modified_count} PROCESSING job(s) to PENDING.")

    elif task == "JOB_SUBMISSION":
        result = await svc._jobs().update_one(
            {"worker_id": worker_id, "status": JobStatus.BATCH_UPLOADING.value},
            {
                "$set": {
                    "status": JobStatus.BATCH_STAGED.value,
                    "worker_id": None,
                    "leased_at": None,
                    "updated_at": svc._now(),
                },
                "$inc": {"job_submit_retries_left": 1},
            },
        )
        logging.info(f"Worker {worker_id} shutdown: rolled back {result.modified_count} BATCH_UPLOADING job(s) to BATCH_STAGED.")

    elif task == "DOC_PARSING":
        result = await svc._docs().update_one(
            {"worker_id": worker_id, "status": DocStatus.PROCESSING.value},
            {
                "$set": {
                    "status": DocStatus.PENDING.value,
                    "worker_id": None,
                    "leased_at": None,
                },
                "$inc": {"retries_left": 1},
            },
        )
        logging.info(f"Worker {worker_id} shutdown: rolled back {result.modified_count} PROCESSING doc(s) to PENDING.")

    else:
        logging.warning(f"Worker {worker_id} shutdown: unknown task '{task}', no rollback performed.")
