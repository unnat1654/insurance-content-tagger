from datetime import datetime, timedelta, timezone

import pytest
from beanie import init_beanie
from bson import ObjectId
from core.config import WORKER_LEASE_TIMEOUT
from core.models.jobs import JobStatus, TaggerDoc, TaggerJob
from core.services.job_handling import init_job_handling_service
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket

# Use a test database to avoid messing with real data
TEST_DB_NAME = "autotagger_test"
MONGO_URI_ENV = "mongodb+srv://Unnat1654:oUx24xhP29h5BZaK@unnatcluster.upvohsl.mongodb.net"

import pytest_asyncio


@pytest_asyncio.fixture
async def db_setup():
    client = AsyncIOMotorClient(MONGO_URI_ENV)
    db = client[TEST_DB_NAME]
    await init_beanie(database=db, document_models=[TaggerJob, TaggerDoc])

    # Patch core.db._db so GridFS operations in the service work
    import core.db as db_mod

    db_mod._db = db

    yield db
    # Cleanup
    await client.drop_database(TEST_DB_NAME)


@pytest_asyncio.fixture
async def job_service(db_setup):
    # Ensure service is initialized
    return init_job_handling_service()


@pytest.mark.asyncio
class TestJobHandlingService:
    async def test_create_job(self, job_service, db_setup):
        job_id = await job_service.create_job(input_blob=b"fake-content")
        assert job_id is not None

        job = await TaggerJob.get(job_id)
        assert job.status == JobStatus.PENDING
        assert job.input_blob_id is not None

        # Verify blob is stored in GridFS and retrievable
        blob = await job_service.download_input_blob(job.input_blob_id)
        assert blob == b"fake-content"

    async def test_lease_pending_job(self, job_service):
        # Create a job first
        job_id = await job_service.create_job(input_blob=b"lease-me")

        worker_id = "test-worker-1"
        expiry = datetime.now(timezone.utc) - timedelta(seconds=WORKER_LEASE_TIMEOUT)

        # Lease it
        leased_job = await job_service.lease_pending_job(worker_id, expiry)
        assert leased_job is not None
        assert str(leased_job["_id"]) == job_id
        assert leased_job["worker_id"] == worker_id
        assert leased_job["status"] == JobStatus.PROCESSING.value

    async def test_create_docs_for_job(self, job_service, db_setup):
        job_id = await job_service.create_job(input_blob=b"docs-parent")

        docs_data = [
            {"job_id": job_id, "ref_id": "ref1", "file_content": b"c1"},
            {"job_id": job_id, "ref_id": "ref2", "file_content": b"c2"},
        ]

        doc_ids = await job_service.create_docs_for_job(job_id, docs_data)
        assert len(doc_ids) == 2

        # Check job status update
        job = await TaggerJob.get(job_id)
        assert job.status == JobStatus.BATCH_STAGED
        assert job.docs_remaining == 2
        # Blob should be cleaned up from GridFS
        assert job.input_blob_id is None

        # Verify GridFS file is actually deleted
        fs = AsyncIOMotorGridFSBucket(db_setup)
        cursor = fs.find({"_id": ObjectId(job.input_blob_id or "000000000000000000000000")})
        files = await cursor.to_list(length=10)
        assert len(files) == 0

    async def test_upload_staged_batch(self, job_service):
        job_id = await job_service.create_job(input_blob=b"batch-me")
        await job_service.create_docs_for_job(job_id, [])  # 0 docs

        # Now it has docs_remaining=0
        worker_id = "batch-worker"
        job = await job_service.upload_staged_batch(worker_id)
        assert job is not None
        assert str(job["_id"]) == job_id
        assert job["status"] == JobStatus.BATCH_UPLOADING.value
