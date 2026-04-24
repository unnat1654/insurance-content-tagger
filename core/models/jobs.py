from datetime import datetime, timezone
from typing import List, Optional

from beanie import Document, Link
from core.config import DOC_RETRIES, JOB_RETRIES, JOB_SUBMIT_RETRIES
from core.schema import CMSDocumentClassification, DocStatus, JobStatus
from pydantic import Field


class TaggerDoc(Document):
    """Individual document belonging to a TaggerJob — stored in its own collection
    so workers can query/index/lease docs independently."""

    job_id: str
    ref_id: str
    file_content_id: Optional[str] = None  # GridFS reference
    file_text: Optional[str] = None
    status: DocStatus = Field(default_factory=lambda: DocStatus.PENDING)
    tags: Optional[CMSDocumentClassification] = None
    retries_left: int = Field(default_factory=lambda: DOC_RETRIES)
    worker_id: Optional[str] = None
    leased_at: Optional[datetime] = None

    class Settings:
        name = "tagger_docs"
        indexes = ["status", "job_id"]


class TaggerJob(Document):
    status: JobStatus = Field(default_factory=lambda: JobStatus.PENDING)
    input_blob_id: Optional[str] = None
    docs: Optional[List[Link[TaggerDoc]]] = None
    docs_remaining: int = 0
    batch_file: Optional[str] = None
    batch_id: Optional[str] = None
    retries_left: int = Field(default_factory=lambda: JOB_RETRIES)
    job_submit_retries_left: int = Field(default_factory=lambda: JOB_SUBMIT_RETRIES)
    worker_id: Optional[str] = None
    leased_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Settings:
        name = "tagger_jobs"
        indexes = ["status"]
