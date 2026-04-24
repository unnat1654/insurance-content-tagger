from typing import List, Optional

from core.config import DOC_TAGS_VERSION
from core.schema.enums import (
    ContentDomain,
    ContentLifecycle,
    CoverageType,
    CustomerSegment,
    DistributionChannel,
    DocumentType,
    LineOfBusiness,
    ProductCategory,
)
from pydantic import BaseModel, Field

# ------------------------------------------------------------------
# Domain Models
# ------------------------------------------------------------------


class CMSDocumentClassification(BaseModel):
    """Structured classification output from LLM/OpenAI."""

    model_config = {"populate_by_name": True}

    content_domain: ContentDomain
    document_type: DocumentType

    line_of_business: Optional[LineOfBusiness] = None
    product_category: Optional[ProductCategory] = None
    coverage_type: Optional[List[CoverageType]] = None
    customer_segment: Optional[List[CustomerSegment]] = None
    distribution_channel: Optional[List[DistributionChannel]] = None

    content_lifecycle: Optional[ContentLifecycle] = None

    country: Optional[str] = None
    state: Optional[str] = None
    regulator: Optional[str] = None
    irdai_number: Optional[str] = None
    effective_date: Optional[str] = None
    expiry_date: Optional[str] = None
    version: Optional[str] = None
    language: Optional[str] = None
    region: Optional[str] = None
    currency: Optional[str] = None

    insurer: Optional[str] = None
    policy_id: Optional[str] = None
    key_phrases: List[str] = Field(default_factory=list)
    user_query_intents: List[str] = Field(default_factory=list)

    v: int = Field(default_factory=lambda: DOC_TAGS_VERSION, alias="_v")
