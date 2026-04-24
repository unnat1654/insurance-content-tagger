import os

from beanie import init_beanie
from core.models.jobs import TaggerDoc, TaggerJob
from motor.motor_asyncio import AsyncIOMotorClient

_db = None


async def init_db() -> None:
    """Initialize Motor client + Beanie ODM for both collections."""
    global _db

    MONGO_DB = os.getenv("MONGO_DB", "autotagger")
    MONGO_HOST = os.getenv("MONGO_HOST", "localhost")
    MONGO_PORT = os.getenv("MONGO_PORT", "27017")
    MONGO_USER = os.getenv("MONGO_INITDB_ROOT_USERNAME", "")
    MONGO_PASS = os.getenv("MONGO_INITDB_ROOT_PASSWORD", "")

    if os.getenv("MONGO_URI"):
        MONGO_URI = os.getenv("MONGO_URI")
    elif MONGO_USER and MONGO_PASS:
        MONGO_URI = f"mongodb://{MONGO_USER}:{MONGO_PASS}@{MONGO_HOST}:{MONGO_PORT}"
    else:
        MONGO_URI = f"mongodb://{MONGO_HOST}:{MONGO_PORT}"

    client = AsyncIOMotorClient(MONGO_URI)
    _db = client[MONGO_DB]
    await init_beanie(
        database=_db,
        document_models=[TaggerJob, TaggerDoc],
    )


def get_db():
    """Return the Motor database instance. Must be called after init_db()."""
    assert _db is not None, "DB not initialized – call init_db() first"
    return _db
