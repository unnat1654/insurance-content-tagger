from typing import List, Literal, Optional

from core.schema.domain import CMSDocumentClassification
from core.schema.enums import BatchStatus
from core.schema.internal import BatchRecord
from pydantic import BaseModel

# ------------------------------------------------------------------
# API Response Models
# ------------------------------------------------------------------

class HealthResponse(BaseModel):
    status: Literal["Healthy", "Unhealthy"]


class JobCreatedResponse(BaseModel):
    job_id: str


class JobCancelledResponse(BaseModel):
    job_id: str
    status: str


class ExtractResponse(BaseModel):
    """Response returned by legacy extraction endpoints (if any)."""
    docs: List[str]


class TagResponse(BaseModel):
    """Response for immediate tagging requests."""
    batch_id: str


class DocResult(BaseModel):
    """Individual document result within a job."""
    ref_id: str
    doc_status: str
    tags: Optional[CMSDocumentClassification] = None


class JobTagsResponse(BaseModel):
    """Full result set for a job."""
    status: str
    docs: Optional[List[DocResult]] = None


class CancelBatchResponse(BaseModel):
    status: BatchStatus


class BatchResponse(BaseModel):
    """Response representing the status and content of an OpenAI batch."""
    batch_status: BatchStatus
    records: Optional[List[BatchRecord]] = None

