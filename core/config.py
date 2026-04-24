import os

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5-nano")
OPENAI_WEBHOOK_SECRET = os.getenv("OPENAI_WEBHOOK_SECRET", "")
TAG_CALLBACK_URL = os.getenv("TAG_CALLBACK_URL", "")

# ── Worker & Job Config ────────────────────────────────────────

WORKER_POLL_INTERVAL = int(os.getenv("WORKER_POLL_INTERVAL", "5"))
WORKER_LEASE_TIMEOUT = int(os.getenv("WORKER_LEASE_TIMEOUT", "600"))

# Retries for processing steps
DOC_RETRIES = int(os.getenv("DOC_RETRIES", "2"))
JOB_RETRIES = int(os.getenv("JOB_RETRIES", "2"))
JOB_SUBMIT_RETRIES = int(os.getenv("JOB_SUBMIT_RETRIES", "3"))
DOC_PROCESSING_TIMEOUT = int(os.getenv("DOC_PROCESSING_TIMEOUT", "1800"))

# Version stamp for doc tags structure
DOC_TAGS_VERSION = int(os.getenv("DOC_TAGS_VERSION", "1"))

# Text Processing Defaults
REPEAT_THRESHOLD = int(os.getenv("REPEAT_THRESHOLD", "2"))
TOP_N_SECTIONS = int(os.getenv("TOP_N_SECTIONS", "5"))
BOTTOM_N_SECTIONS = int(os.getenv("BOTTOM_N_SECTIONS", "2"))


# Obsolete

LOCAL_DIR = "app/data"

REMOTE_DIR = "/home/ai-labs/autotagger-storage"
