# Insurance Content Autotagger

**Turn a pile of insurance documents into structured, queryable metadata.**

Upload policy wordings, brochures, claim forms, or any insurance content — get back a rich JSON classification: line of business, product category, coverage type, regulator, insurer, policy ID, key phrases, and more. Built for CMS ingestion pipelines that need to tag tens of thousands of documents without losing throughput or reliability.

---

## What It Does

Submit documents (files, URLs, or a mix) to a single endpoint. A job ID comes back immediately. Behind the scenes:

1. Input is packaged and persisted.
2. Worker pool parses each document with `unstructured` (layout-aware PDF/Office extraction).
3. Cleaned text is bundled into an OpenAI LLM Batch request using structured output against a strict Pydantic schema.
4. Results are cached, and an optional webhook callback forwards tags to your CMS.

One POST in. Structured tags out. No blocking, no lost jobs, no duplicated work.

---

## Sample: In → Out

**Request** — `POST /tag` with a motor policy PDF attached:

```bash
curl -X POST http://localhost:8000/tag \
  -F "files=@motor-private-car-policy.pdf" \
  -F "ref_ids=policy-001"
# → { "job_id": "65f3c1a2e4b0..." }
```

**Poll** — `GET /tag/get-tags?job_id=65f3c1a2e4b0...`

**Response** (excerpt from a real run — see [get-tags.json](get-tags.json) for full output):

```json
{
  "batch_status": "completed",
  "records": [
    {
      "custom_id": "0",
      "status": "SUCCESS",
      "tags": {
        "content_domain": "product_underwriting",
        "document_type": "policy_wordings",
        "line_of_business": "MOTOR",
        "product_category": "comprehensive_motor",
        "coverage_type": ["base_cover", "exclusion"],
        "customer_segment": ["individual"],
        "country": "India",
        "state": "Tamil Nadu",
        "regulator": "IRDAI",
        "language": "English",
        "currency": "INR",
        "insurer": "Cholamandalam MS General Insurance Company Limited",
        "policy_id": "IRDAN123RP0001V03100001",
        "key_phrases": [
          "MOTOR PRIVATE CAR PACKAGE POLICY",
          "Insureds Declared Value (IDV)",
          "Liability to Third Parties",
          "Personal Accident Cover for Owner-Driver",
          "No Claim Bonus"
        ],
        "user_query_intents": [
          "product_underwriting",
          "legal_compliance_regulatory"
        ]
      }
    }
  ]
}
```

Per-document `SUCCESS` / `ERROR` status means a single bad PDF never blocks the rest of the batch.

---

## Tech Stack

| Layer | Tool |
|-------|------|
| **API** | FastAPI + Uvicorn |
| **Schema / validation** | Pydantic v2 |
| **Database + queue** | MongoDB 6 (via Motor + Beanie ODM) |
| **LLM** | OpenAI Batch API (`gpt-4o-mini` by default) with structured-output guarantees |
| **Document parsing** | `unstructured[all-docs]` (layout-aware, handles PDF/DOCX/HTML/images) |
| **Orchestration** | Docker Compose — API, worker replicas, MongoDB on one network |
| **Runtime** | Python 3.11+, async throughout |

No Redis. No Celery. No broker. MongoDB plays all three roles.

---

## Quickstart

```bash
# 1. Clone + configure
cp .env.example .env          # edit OPENAI_API_KEY, callback URL, etc.

# 2. Boot the stack (API + 3 workers + MongoDB)
docker compose up -d

# 3. Submit work
curl -X POST http://localhost:8000/tag \
  -F "files=@your-policy.pdf"

# 4. Poll results (or wait for webhook)
curl "http://localhost:8000/tag/get-tags?job_id=<job_id>"
```

Interactive API explorer at `http://localhost:8000/docs` once running.

---

## API Surface

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/tag` | Submit files / links for tagging. Returns `job_id`. |
| `GET` | `/tag/get-tags?job_id=…` | Fetch tags (lazy — pulls from OpenAI if batch just finished). |
| `POST` | `/tag/cancel?job_id=…` | Cancel pending work + OpenAI batch. |
| `POST` | `/tag/hook` | OpenAI webhook receiver → auto-saves + forwards to `TAG_CALLBACK_URL`. |
| `GET` | `/` | Health check. |

---

## Classification Schema

Every document is tagged against a strict enum-backed Pydantic model — the LLM cannot return free-form garbage outside the allowed values.

```python
class CMSDocumentClassification(BaseModel):
    content_domain: ContentDomain          # product_underwriting, sales_enablement, ...
    document_type: DocumentType            # policy_wordings, claim_form, faq, ...
    line_of_business: LineOfBusiness | None    # MOTOR, HEALTH, LIFE, ...
    product_category: ProductCategory | None
    coverage_type: list[CoverageType] | None
    customer_segment: list[CustomerSegment] | None
    distribution_channel: list[DistributionChannel] | None
    content_lifecycle: ContentLifecycle | None

    # Free-text metadata
    country: str | None
    state: str | None
    regulator: str | None
    insurer: str | None
    policy_id: str | None
    language: str | None
    currency: str | None
    effective_date: str | None
    expiry_date: str | None

    key_phrases: list[str]                 # Salient document phrases
    user_query_intents: list[str]          # What a retrieval system would use this doc for
```

See [core/schema/enums.py](core/schema/enums.py) for the full enum vocabulary (7 content domains, 40+ document types, full LOB/coverage/segment taxonomy).

---

## Architecture

### MongoDB-Only Design (No Redis)

> [!IMPORTANT]
> **Reliability-first.** MongoDB serves as database *and* job queue using atomic lease-based polling. Zero broker dependency.

### How Workers Claim Work

Workers use MongoDB's `find_one_and_update` with atomic filter-and-set to **lease** pending jobs. Only one worker wins a document, even with many workers polling concurrently.

```python
# Atomic lease — only one worker wins
job = await TaggerJob.find_one_and_update(
    {"status": "pending"},                           # filter: find a pending job
    {"$set": {"status": "processing", "leased_at": now, "worker_id": worker_id}},
    sort=[("created_at", 1)],                        # oldest first (FIFO)
)
# job is None if nothing pending — worker sleeps and retries
```

**Why safe:**
- `find_one_and_update` is atomic — two workers never get the same document.
- `created_at` sort gives FIFO ordering.
- `worker_id` + `leased_at` enable stale-lease detection for crash recovery.

### Stale Lease Recovery

If a worker crashes mid-processing, a periodic tick in every worker resets abandoned leases:

```python
stale_threshold = datetime.utcnow() - timedelta(minutes=WORKER_LEASE_TIMEOUT)
await TaggerJob.update_many(
    {
        "status": "processing",
        "leased_at": {"$lt": stale_threshold},
        "retries_left": {"$gt": 0}
    },
    {"$set": {"status": "pending", "worker_id": None, "leased_at": None},
     "$inc": {"retries_left": -1}}
)
```

### End-to-End Flow

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI API
    participant DB as MongoDB
    participant Worker as Worker Service
    participant OpenAI as OpenAI Batch API

    Note over Client,OpenAI: Phase 1: Job Submission

    Client->>API: POST /tag (files/links)
    activate API
    API->>DB: Create TaggerJob (status=PENDING, store input_blob)
    API-->>Client: Return job_id
    deactivate API

    Note over Client,OpenAI: Phase 2: Job Expansion (Priority 3)

    loop Poll for pending jobs
        Worker->>DB: atomic lease(job.status=PENDING)
    end
    activate Worker
    Worker->>Worker: Extract ref_ids from input_blob
    Worker->>DB: Insert TaggerDoc records (status=PENDING)
    Worker->>DB: Update Job (status=BATCH_STAGED, docs_remaining=N)
    deactivate Worker

    Note over Client,OpenAI: Phase 3: Doc Parsing (Priority 4)

    loop Poll for pending docs
        Worker->>DB: atomic lease(doc.status=PENDING)
    end
    activate Worker
    Worker->>Worker: Parse & Clean Text
    Worker->>DB: Update Doc (status=PARSED, file_text=...)
    Worker->>DB: Decrement Job.docs_remaining
    deactivate Worker

    Note over Client,OpenAI: Phase 4: Batch Submission (Priority 1)

    Worker->>DB: Check if Job.docs_remaining == 0
    activate Worker
    Worker->>Worker: Build Batch JSONL
    Worker->>OpenAI: Upload & Create Batch
    OpenAI-->>Worker: batch_id
    Worker->>DB: Update Job (status=BATCH_SUBMITTED, batch_id=...)
    deactivate Worker

    Note over Client,OpenAI: Phase 5: Result Retrieval

    Client->>API: GET /tag/get-tags?job_id=...
    activate API
    API->>DB: Query job
    alt Already completed
        API-->>Client: Return cached tags
    else Batch submitted
        API->>OpenAI: Retrieve batch results
        OpenAI-->>API: Tags
        API->>DB: Store tags in TaggerDoc, Job status=COMPLETED
        API-->>Client: Return tags
    end
    deactivate API
```

---

## Data Model (Beanie)

Two collections — Jobs and Docs are decoupled so many workers can parse the docs of one job in parallel.

```python
class JobStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    BATCH_STAGED = "batch_staged"       # Docs created, waiting for parsing
    BATCH_UPLOADING = "batch_uploading" # Uploading to OpenAI
    BATCH_SUBMITTED = "batch_submitted" # Submitted to OpenAI
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"

class DocStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    PARSED = "parsed"
    TAGGED = "tagged"
    FAILED = "failed"

class TaggerJob(Document):
    status: JobStatus
    input_blob: bytes                # Raw input zip/file
    docs_remaining: int              # Counter for synchronization
    batch_id: str                    # OpenAI Batch ID
    retries_left: int
    job_submit_retries_left: int
    worker_id: str
    leased_at: datetime

class TaggerDoc(Document):
    job_id: str                      # Reference to parent job
    ref_id: str                      # File ID within job
    file_content: bytes              # Raw content (cleared after parsing)
    file_text: str                   # Parsed text
    status: DocStatus
    tags: CMSDocumentClassification
    retries_left: int
    worker_id: str
    leased_at: datetime
```

---

## Worker Design

A single worker process handles multiple priorities in a `_tick` loop — no separate pools for different tasks.

### Priority Levels

1. **Crash Recovery & Batch Submission** — `BATCH_STAGED` jobs where `docs_remaining == 0`. Submit to OpenAI.
2. **Failure Scavenging** — expired leases with `retries=0` → mark `FAILED`.
3. **Job Processing** — lease `PENDING` jobs, extract files, create `TaggerDoc` entries.
4. **Doc Parsing** — lease `PENDING` docs, parse with `unstructured`, decrement job counter.

### Tick Flow

```mermaid
flowchart TD
    Start((Start Tick)) --> P1{Priority 1:\nReady Batch?}

    P1 -- Yes --> SubmitBatch[Submit Batch to OpenAI]
    SubmitBatch --> Success{Success?}
    Success -- Yes --> UpdateJob[Job: BATCH_SUBMITTED] --> End((End Tick))
    Success -- No --> FailJob[Job: FAILED] --> End

    P1 -- No --> P2{Priority 2:\nFailures?}
    P2 -- Yes --> MarkFail[Mark Expired Jobs/Docs FAILED] --> End

    P2 -- No --> P3{Priority 3:\nPending Job?}
    P3 -- Yes --> LeaseJob[Lease Job]
    LeaseJob --> Extract[Extract Files]
    Extract --> CreateDocs[Create TaggerDocs]
    CreateDocs --> UpdateJobStaged[Job: BATCH_STAGED] --> End
    LeaseJob -- Error --> FailJob2[Job: FAILED] --> End

    P3 -- No --> P4{Priority 4:\nPending Doc?}
    P4 -- Yes --> LeaseDoc[Lease Doc]
    LeaseDoc --> Parse[Parse & Clean Text]
    Parse -- Error --> FailDoc[Doc: FAILED] --> Decr
    Parse -- Success --> SaveDoc[Doc: PARSED]
    SaveDoc --> Decr[Decrement Job.docs_remaining]
    Decr --> Zero{Remaining == 0?}
    Zero -- Yes --> SubmitBatch2[Submit Batch to OpenAI] --> UpdateJobSub[Job: BATCH_SUBMITTED] --> End
    Zero -- No --> End

    P4 -- No --> Sleep[Sleep] --> Start
```

---

## Error Handling & Recovery

No multi-document transactions — we lean on **idempotency** and **compensation**.

| Failure Scenario | Detection | Recovery |
|------------------|-----------|----------|
| **Worker Crash (Job)** | `leased_at` < `now - timeout` | Retries decremented. Status reset to `PENDING`. |
| **Worker Crash (Doc)** | `leased_at` < `now - timeout` | Retries decremented. Status reset to `PENDING`. |
| **Max Retries Exceeded** | `retries_left <= 0` | Priority 2 scavenger marks `FAILED`. |
| **Batch Submit Fail** | Exception / network error | Job marked `FAILED` immediately. |
| **Parse Error** | Exception in `unstructured` | Doc marked `FAILED`. Counter decremented to unblock batch. |
| **Decrement Fail** | DB / network error | Rollback: doc reverts to `PROCESSING` for retry. |

---

## Scaling

Workers are horizontal-scale-ready — just bump `WORKER_REPLICAS` in `.env`. All coordination is via atomic MongoDB ops, so N workers process N× faster with no config change.

```bash
WORKER_REPLICAS=10 docker compose up -d --scale worker=10
```

Resource notes: each worker reserves ~1 GB RAM because `unstructured`'s YOLOx layout model loads at startup. Tune `WORKER_MEM_LIMIT` / `WORKER_CPUS` per your hardware.

---

## Configuration Highlights

All via `.env` (see [.env.example](.env.example)):

| Var | Purpose |
|-----|---------|
| `OPENAI_API_KEY` | Required. |
| `OPENAI_MODEL` | Default `gpt-4o-mini`. Swap for any structured-output-capable model. |
| `TAG_CALLBACK_URL` | Optional. When set, tags are POSTed here on batch completion. |
| `WORKER_REPLICAS` | Horizontal scale knob. |
| `WORKER_LEASE_TIMEOUT` | Seconds before a leased doc/job is considered dead. |
| `DOC_RETRIES` / `JOB_RETRIES` | Retry budgets per task type. |
| `REPEAT_THRESHOLD` / `TOP_N_SECTIONS` / `BOTTOM_N_SECTIONS` | Text-cleaning heuristics (strip boilerplate repeats, focus on signal). |

---

## Project Layout

```
api/         FastAPI controllers + app entrypoint
core/
  models/    Beanie document models (Jobs, Docs)
  schema/    Pydantic request/response + domain + enums
  services/  Input packaging, text processing, OpenAI batch, job handling
workers/     Worker tick loop
tests/       Pytest suite
docs/        Internal architecture notes
```

For deeper internal design rationale see [docs/architecture.md](docs/architecture.md).

---

## Summary

1. **MongoDB-Only** — DB + Job Queue + Doc Queue in one store.
2. **Multi-Stage Pipeline** — Job Expansion → Doc Parsing → Batch Submission → Result Polling.
3. **Atomic Everything** — `find_one_and_update` + `$inc` for lock-free coordination.
4. **Resilient by Default** — leases prevent double-processing, retries absorb transient faults, timeouts recover from dead workers.
5. **Structured Output Guaranteed** — OpenAI responses validate against the Pydantic schema before they hit your callback.
