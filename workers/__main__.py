"""Worker entry point: ``python -m workers``."""

import asyncio
import logging
import signal

from dotenv import find_dotenv, load_dotenv


async def main() -> None:
    load_dotenv(find_dotenv())

    from core.db import init_db
    from core.services.job_handling import init_job_handling_service
    from core.services.tagging_openai import init_openai_tagging_service

    from workers.worker import WorkerService

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    )

    await init_db()
    init_openai_tagging_service()
    init_job_handling_service()

    worker = WorkerService()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: asyncio.create_task(shutdown_handler(worker, s)))

    await worker.run()


async def shutdown_handler(worker, sig):
    from core.services.job_handling import handle_worker_shutdown

    logging.info(f"Received signal {sig.name}, initiating graceful shutdown...")
    worker._running = False
    await handle_worker_shutdown(worker._worker_id, worker._current_task)
    logging.info("Worker shutdown cleanup complete.")


if __name__ == "__main__":
    asyncio.run(main())
