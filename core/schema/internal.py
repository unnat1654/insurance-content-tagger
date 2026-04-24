from pydantic import BaseModel
from typing import List, Optional

from core.schema.enums import BatchRecordStatus, BatchStatus
from core.schema.domain import CMSDocumentClassification

# ------------------------------------------------------------------
# Internal / Service Models
# ------------------------------------------------------------------

class BatchRecord(BaseModel):
    """Single record result from an OpenAI batch process."""
    custom_id: str
    status: BatchRecordStatus
    tags: Optional[CMSDocumentClassification] = None

