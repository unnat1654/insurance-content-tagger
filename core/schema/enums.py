from enum import Enum

# ------------------------------------------------------------------
# Enums: Content Classification
# ------------------------------------------------------------------

class ContentDomain(str, Enum):
    MARKETING_ACQUISITION = "marketing_acquisition"
    SALES_ENABLEMENT = "sales_enablement"
    CUSTOMER_EXPERIENCE_SERVICING = "customer_experience_servicing"
    PRODUCT_UNDERWRITING = "product_underwriting"
    LEGAL_COMPLIANCE_REGULATORY = "legal_compliance_regulatory"
    CORPORATE_INVESTOR = "corporate_investor"
    TECHNOLOGY_PLATFORM = "technology_platform"


class DocumentType(str, Enum):
    # Web & Page Content
    LANDING_PAGE = "landing_page"
    PRODUCT_PAGE = "product_page"
    CATEGORY_PAGE = "category_page"
    CAMPAIGN_MICROSITE = "campaign_microsite"
    INFORMATIONAL_PAGE = "informational_page"
    SEO_BLOG_ARTICLE = "seo_blog_article"

    # Marketing Collateral
    BROCHURE = "brochure"
    FLYER = "flyer"
    POSTER = "poster"
    EMAIL_TEMPLATE = "email_template"
    BANNER_CREATIVE = "banner_creative"
    SOCIAL_MEDIA_CONTENT = "social_media_content"

    # Policy & Contractual
    POLICY_WORDINGS = "policy_wordings"
    TERMS_AND_CONDITIONS = "terms_and_conditions"
    ENDORSEMENT = "endorsement"
    RIDER = "rider"
    POLICY_SCHEDULE = "policy_schedule"
    PROPOSAL_FORM = "proposal_form"

    # Claims & Servicing
    CLAIM_FORM = "claim_form"
    CLAIM_INTIMATION_GUIDE = "claim_intimation_guide"
    CLAIM_SETTLEMENT_LETTER = "claim_settlement_letter"
    DISCHARGE_VOUCHER = "discharge_voucher"
    NETWORK_LIST = "network_list"

    # Sales & Channel
    SALES_PITCH_DECK = "sales_pitch_deck"
    PRODUCT_COMPARISON_SHEET = "product_comparison_sheet"
    BENEFIT_ILLUSTRATION = "benefit_illustration"
    COMMISSION_STRUCTURE = "commission_structure"
    AGENT_HANDBOOK = "agent_handbook"

    # Legal & Regulatory
    POLICYHOLDER_NOTICE = "policyholder_notice"
    REGULATORY_CIRCULAR = "regulatory_circular"
    COMPLIANCE_CERTIFICATE = "compliance_certificate"
    GRIEVANCE_RESSAL_DOCUMENT = "grievance_redressal_document"
    OMBUDSMAN_INFORMATION = "ombudsman_information"

    # Knowledge Base
    FAQ = "faq"
    HOW_TO_GUIDE = "how_to_guide"
    TUTORIAL = "tutorial"
    EXPLAINER = "explainer"
    TROUBLESHOOTING_ARTICLE = "troubleshooting_article"

    # Data / Forms
    APPLICATION_FORM = "application_form"
    KYC_FORM = "kyc_form"
    DATA_SHEET = "data_sheet"
    RATE_TABLE = "rate_table"


class LineOfBusiness(str, Enum):
    LIFE = "LIFE"
    HEALTH = "HEALTH"
    MOTOR = "MOTOR"
    TRAVEL = "TRAVEL"
    HOME = "HOME"
    COMMERCIAL_SME = "COMMERCIAL_SME"
    CROP_RURAL = "CROP_RURAL"


class ProductCategory(str, Enum):
    TERM_LIFE = "term_life"
    ULIP = "ulip"
    ENDOWMENT = "endowment"
    FAMILY_FLOATER = "family_floater"
    INDIVIDUAL_HEALTH = "individual_health"
    THIRD_PARTY_MOTOR = "third_party_motor"
    COMPREHENSIVE_MOTOR = "comprehensive_motor"
    GROUP_INSURANCE = "group_insurance"


class CoverageType(str, Enum):
    BASE_COVER = "base_cover"
    ADD_ON_RIDER = "add_on_rider"
    OPTIONAL_COVER = "optional_cover"
    EXCLUSION = "exclusion"
    WAITING_PERIOD = "waiting_period"


class CustomerSegment(str, Enum):
    INDIVIDUAL = "individual"
    FAMILY = "family"
    SENIOR_CITIZEN = "senior_citizen"
    CORPORATE = "corporate"
    SME = "sme"
    RURAL_MICRO = "rural_micro"


class DistributionChannel(str, Enum):
    DIRECT_DIGITAL = "direct_digital"
    AGENT = "agent"
    BROKER = "broker"
    BANCASSURANCE = "bancassurance"
    CORPORATE_PARTNER = "corporate_partner"
    MARKETPLACE = "marketplace"


class ContentLifecycle(str, Enum):
    DRAFT = "draft"
    REVIEWED = "reviewed"
    APPROVED = "approved"
    PUBLISHED = "published"
    ARCHIVED = "archived"
    DEPRECATED = "deprecated"


# ------------------------------------------------------------------
# Enums: Processing Status
# ------------------------------------------------------------------

class BatchStatus(str, Enum):
    VALIDATING = "validating"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    FINALIZING = "finalizing"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


# ------------------------------------------------------------------
# Enums: Job Status
# ------------------------------------------------------------------


class BatchRecordStatus(str, Enum):
    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    EMPTY = "EMPTY"


class JobStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    BATCH_STAGED = "batch_staged"
    BATCH_UPLOADING = "batch_uploading"
    BATCH_SUBMITTED = "batch_submitted"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"


class DocStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    CANCELLED = "cancelled"
    PARSED = "parsed"
    TAGGED = "tagged"
    FAILED = "failed"