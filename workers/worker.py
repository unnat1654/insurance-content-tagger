import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum

from core.config import (
    DOC_PROCESSING_TIMEOUT,
    DOC_RETRIES,
    WORKER_LEASE_TIMEOUT,
    WORKER_POLL_INTERVAL,
)
from core.models.jobs import DocStatus
from core.services.input_packaging import DocumentPackagingService
from core.services.job_handling import get_job_handling_service
from core.services.tagging_openai import get_openai_tagging_service
from core.services.text_processing import TextProcessingService


class WorkerTask(str, Enum):
    IDLE = "IDLE"
    FAILING_EXPIRED_TASKS = "FAILING_EXPIRED_TASKS"
    JOB_STAGING = "JOB_STAGING"
    JOB_SUBMISSION = "JOB_SUBMISSION"
    DOC_PARSING = "DOC_PARSING"


class WorkerService:
    def __init__(self) -> None:
        self._worker_id = f"worker-{uuid.uuid4().hex[:8]}"
        self._running = True
        self._current_task = WorkerTask.IDLE

    @property
    def _svc(self):
        return get_job_handling_service()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _lease_expiry(self) -> datetime:
        return self._now() - timedelta(seconds=WORKER_LEASE_TIMEOUT)

    # ── Main Loop ──────────────────────────────────────────────────

    async def run(self) -> None:
        while self._running:
            try:
                did_work = await self._tick()
            except Exception:
                logging.exception("Worker tick failed")
                did_work = False

            if not did_work:
                await asyncio.sleep(WORKER_POLL_INTERVAL)

    async def _tick(self) -> bool:
        """Single work cycle. Returns True if any work was done."""

        # Priority 1: batch submission
        self._current_task = WorkerTask.JOB_SUBMISSION
        if await self._submit_ready_job():
            self._current_task = WorkerTask.IDLE
            return True
        self._current_task = WorkerTask.IDLE

        # Priority 2: Mark expired + no-retries as FAILED
        self._current_task = WorkerTask.FAILING_EXPIRED_TASKS
        await self._fail_expired_tasks()
        self._current_task = WorkerTask.IDLE

        # Priority 3: Lease a PENDING job (or re-lease expired PROCESSING)
        self._current_task = WorkerTask.JOB_STAGING
        if await self._find_and_process_job():
            self._current_task = WorkerTask.IDLE
            return True
        self._current_task = WorkerTask.IDLE

        # Priority 4: Lease a doc for parsing
        self._current_task = WorkerTask.DOC_PARSING
        if await self._find_and_parse_doc():
            self._current_task = WorkerTask.IDLE
            return True
        self._current_task = WorkerTask.IDLE

        return False

    # ── Priority 1: Submit Ready Jobs ──────────────────────────────

    async def _submit_ready_job(self) -> bool:
        job = await self._svc.upload_staged_batch(self._worker_id)
        if job is None:
            return False

        await self._submit_batch_for_job(job)
        return True

    async def _submit_batch_for_job(self, job: dict) -> None:
        job_id = str(job["_id"])

        doc_texts, doc_ref_ids = await self._svc.get_parsed_doc_texts(job_id)

        if not doc_texts:
            return

        try:
            openai_svc = get_openai_tagging_service()
            batch_id = await openai_svc.submit_batch(doc_texts, doc_ref_ids)
        except Exception:
            logging.exception(f"Failed to submit batch for job {job['_id']}")
            return

        await self._svc.set_job_batch_submitted(job["_id"], batch_id)

    # ── Priority 2: Mark Failures ──────────────────────────────

    async def _fail_expired_tasks(self) -> bool:
        failed_jobs_count = await self._svc.fail_expired_jobs(self._lease_expiry())
        failed_docs_count = await self._svc.fail_expired_docs(self._lease_expiry())
        return bool(failed_jobs_count or failed_docs_count)

    # ── Priority 3: Job Processing (blob extraction) ───────────────

    async def _find_and_process_job(self) -> bool:
        job = await self._svc.lease_pending_job(self._worker_id, self._lease_expiry())
        if job is None:
            return False

        await self._extract_blob_and_create_docs(job)

        return True

    async def _extract_blob_and_create_docs(self, job: dict) -> None:
        try:
            job_id = str(job["_id"])
            blob_id: str | None = job.get("input_blob_id")

            if not blob_id:
                return

            input_blob = await self._svc.download_input_blob(blob_id)

            packaged_docs = await DocumentPackagingService.extract(input_blob)
            if not packaged_docs:
                return

            docs_data = [
                {
                    "job_id": job_id,
                    "ref_id": pkg.ref_id,
                    "file_content": pkg.content,  # service will upload to GridFS
                    "file_text": None,
                    "worker_id": None,
                    "leased_at": None,
                    "tags": None,
                    "status": DocStatus.PENDING.value,
                    "retries_left": DOC_RETRIES,
                }
                for pkg in packaged_docs
            ]

            await self._svc.create_docs_for_job(job_id, docs_data)
        except Exception:
            _jid = job.get("_id", "<unknown>")
            logging.exception(f"Failed to extract blob and create docs for job {_jid}")
            return

    # ── Priority 4: Doc Parsing ────────────────────────────────────

    async def _find_and_parse_doc(self) -> bool:
        doc = await self._svc.lease_pending_doc(self._worker_id, self._lease_expiry())
        if doc is None:
            return False

        await self._parse_doc(doc)

        return True

    async def _heartbeat_loop(self, doc_id) -> None:
        """Renew the doc lease periodically while OCR runs in the executor."""
        interval = WORKER_LEASE_TIMEOUT / 3
        try:
            while True:
                await asyncio.sleep(interval)
                alive = await self._svc.renew_doc_lease(doc_id, self._worker_id)
                if not alive:
                    logging.warning(f"Lease renewal failed for doc {doc_id} — doc may have been swept")
                    break
        except asyncio.CancelledError:
            pass  # normal: parsing completed or timed out

    async def _parse_doc(self, doc: dict):
        doc_id = doc["_id"]
        raw_content: bytes | None = doc.get("file_content")

        if not raw_content:
            return

        # Run OCR in a thread so the event loop can fire heartbeats
        loop = asyncio.get_event_loop()
        heartbeat_task = asyncio.create_task(self._heartbeat_loop(doc_id))

        try:
            text = await asyncio.wait_for(
                loop.run_in_executor(None, TextProcessingService.get_cleaned_text, raw_content),
                timeout=DOC_PROCESSING_TIMEOUT,
            )
        except asyncio.TimeoutError:
            logging.error(f"Doc {doc_id} exceeded {DOC_PROCESSING_TIMEOUT}s timeout — failing")
            heartbeat_task.cancel()
            await self._svc.fail_doc(doc_id)
            return
        except Exception:
            logging.exception(f"Failed to parse doc {doc_id}")
            heartbeat_task.cancel()
            return
        finally:
            heartbeat_task.cancel()

        if not text or not text.strip():
            return

        try:
            await self._svc.set_doc_parsed(doc_id, text)
        except Exception:
            logging.exception(f"Failed to save parsed doc {doc_id}")
