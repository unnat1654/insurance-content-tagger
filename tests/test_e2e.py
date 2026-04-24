import pytest
import asyncio
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie

from api.main import app
from core.models.jobs import TaggerJob, TaggerDoc, JobStatus
from core.services.job_handling import init_job_handling_service, get_job_handling_service
from core.schema.internal import BatchRecord, BatchRecordStatus
from core.schema.domain import CMSDocumentClassification, ContentDomain, DocumentType
from workers.worker import WorkerService

# Use the same test DB as integration tests
TEST_DB_NAME = "autotagger_e2e_test"
MONGO_URI_ENV = "mongodb+srv://Unnat1654:oUx24xhP29h5BZaK@unnatcluster.upvohsl.mongodb.net"

import pytest_asyncio

from httpx import AsyncClient, ASGITransport

@pytest_asyncio.fixture
async def test_client():
    async def mock_init_db():
        pass

    with patch("core.db.init_db", side_effect=mock_init_db):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client

@pytest_asyncio.fixture(autouse=True)
async def db_override():
    # Initialize DB for the test app
    client = AsyncIOMotorClient(MONGO_URI_ENV)
    await init_beanie(database=client[TEST_DB_NAME], document_models=[TaggerJob, TaggerDoc])
    
    # Also init service
    init_job_handling_service()
    
    yield
    
    # Cleanup
    await client.drop_database(TEST_DB_NAME)

@pytest.mark.asyncio
async def test_e2e_flow(test_client):
    # 1. Upload File
    files = [("files", ("test_doc.txt", b"This is a health insurance policy.", "text/plain"))]
    response = await test_client.post("/tag", files=files)
    assert response.status_code == 200
    data = response.json()
    job_id = data["job_id"]
    assert job_id is not None

    # 2. Verify Initial Status
    response = await test_client.get(f"/tag/get-tags?job_id={job_id}")
    assert response.status_code == 200
    # The API returns BatchResponse with batch_status=IN_PROGRESS
    assert response.json()["batch_status"] == "in_progress"

    # ... (Worker simulation code remains same)
    
    # 5. Verify Final Result via API
    response = await test_client.get(f"/tag/get-tags?job_id={job_id}")

    # 3. Simulate Worker - Process Job (Extract & Stage)
    worker = WorkerService()
    
    # Mock OpenAI service to avoid real calls
    from unittest.mock import AsyncMock, patch
    with patch("workers.worker.get_openai_tagging_service") as mock_openai_getter:
        mock_openai = MagicMock()
        mock_openai.submit_batch = AsyncMock(return_value="batch_123")
        mock_openai_getter.return_value = mock_openai
        
        # Tick 1: Lease Job & Create Docs
        print("--- Tick 1 ---")
        did_work = await worker._tick()
        print(f"Tick 1 result: {did_work}")
        assert did_work is True
        
        # Check Job Status: Should be BATCH_STAGED
        job_db = await TaggerJob.get(job_id)
        print(f"Job Status after Tick 1: {job_db.status}, Docs Remaining: {job_db.docs_remaining}")
        assert job_db.status == JobStatus.BATCH_STAGED

        # Tick 2: Lease Doc & Parse
        # We have 1 doc.
        print("--- Tick 2 ---")
        did_work = await worker._tick()
        print(f"Tick 2 result: {did_work}")
        assert did_work is True # Found a doc and parsed it
        
        # Check Job Status after Tick 2
        job_db = await TaggerJob.get(job_id)
        print(f"Job Status after Tick 2: {job_db.status}, Docs Remaining: {job_db.docs_remaining}")

        # Tick 3: Submit Ready Job
        # Now docs_remaining should be 0 (parsed).
        # Worker Priority 1 is submit ready job.
        print("--- Tick 3 ---")
        did_work = await worker._tick()
        print(f"Tick 3 result: {did_work}")
        assert did_work is True
        
        mock_openai.submit_batch.assert_called_once()
        
        # Job Status should be BATCH_SUBMITTED
        job_db = await TaggerJob.get(job_id)
        print(f"Job Status after Tick 3: {job_db.status}")
        assert job_db.status == JobStatus.BATCH_SUBMITTED
        assert job_db.batch_id == "batch_123"

    # 4. Simulate OpenAI Completion (Callback/Polling)
    # We manually save tags as if batch completed.
    fake_tags = CMSDocumentClassification(
        content_domain=ContentDomain.PRODUCT_UNDERWRITING,
        document_type=DocumentType.POLICY_WORDINGS,
        insurer="Test Insurer",
        policy_id="P123",
        key_phrases=["health", "coverage"],
        user_query_intents=["benefit check"]
    )
    
    # We need the ref_id of the doc.
    doc_texts, doc_ids = await get_job_handling_service().get_parsed_doc_texts(job_id)
    ref_id = doc_ids[0]
    
    records = [
        BatchRecord(
            custom_id=ref_id,
            status=BatchRecordStatus.SUCCESS,
            tags=fake_tags
        )
    ]
    
    await get_job_handling_service().save_job_tags(job_id, records)

    # 5. Verify Final Result via API
    response = await test_client.get(f"/tag/get-tags?job_id={job_id}")
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["batch_status"] == "completed"
    assert len(res_data["records"]) == 1
    assert res_data["records"][0]["tags"]["insurer"] == "Test Insurer"
