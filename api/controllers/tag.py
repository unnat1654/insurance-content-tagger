from typing import List, Optional

import httpx
from core.config import TAG_CALLBACK_URL
from core.models.jobs import JobStatus
from core.schema import BatchResponse, BatchStatus, JobCancelledResponse, JobCreatedResponse
from core.services.input_packaging import DocumentPackagingService
from core.services.job_handling import get_job_handling_service
from core.services.tagging_openai import get_openai_tagging_service
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile

tag_controller = APIRouter()


@tag_controller.post(
    "",
    response_model=JobCreatedResponse,
    summary="Submit documents for tagging (async job)",
    description=(
        "Accepts document files or links (with optional ref_ids), packages them, "
        "creates a background tagging job, and returns the job_id for tracking."
    ),
    responses={
        400: {
            "description": "Bad Request – invalid input",
            "content": {"application/json": {"example": {"detail": "Either files or links must be provided"}}},
        },
        500: {
            "description": "Internal Server Error – packaging or job creation failed",
            "content": {"application/json": {"example": {"detail": "Failed to create tagging job"}}},
        },
    },
)
async def tag(
    files: Optional[List[UploadFile]] = File(None),
    links: Optional[List[str]] = Form(None),
    ref_ids: Optional[List[str]] = Form(None),
):
    try:
        parsed_files = None
        if files:
            parsed_files = []
            for file in files:
                content = await file.read()
                parsed_files.append((str(file.filename), content))

        blob = await DocumentPackagingService.package(
            files=parsed_files,
            links=links,
            ref_ids=ref_ids,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to package documents: {e}",
        )

    try:
        job_id = await get_job_handling_service().create_job(blob)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create tagging job: {e}",
        )

    return JobCreatedResponse(job_id=job_id)


@tag_controller.post(
    "/cancel",
    response_model=JobCancelledResponse,
    summary="Cancel a tagging job",
    description=(
        "Cancels a tagging job by job_id. Sets the job status to cancelled, "
        "removes the input blob, zeroes retries, and cancels all pending documents. "
        "If the job had a batch submitted to OpenAI, the batch is cancelled first."
    ),
    responses={
        404: {
            "description": "Not Found – job_id does not exist",
            "content": {"application/json": {"example": {"detail": "Job 'abc-123' not found"}}},
        },
        500: {
            "description": "Internal Server Error – cancellation failed",
            "content": {"application/json": {"example": {"detail": "Failed to cancel job"}}},
        },
    },
)
async def cancel(job_id: str = Query(...)):
    job_svc = get_job_handling_service()

    try:
        batch_id = await job_svc.get_batch_id_if_submitted(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to check job status: {e}")

    if batch_id:
        try:
            await get_openai_tagging_service().cancel_batch(batch_id)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to cancel OpenAI batch: {e}",
            )

    try:
        await job_svc.cancel_job(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to cancel job: {e}",
        )

    return JobCancelledResponse(job_id=job_id, status="cancelled")


@tag_controller.get(
    "/get-tags",
    response_model=BatchResponse,
    summary="Get tagging results for a job",
    description=(
        "Returns the current status of a tagging job as a BatchResponse. "
        "If still processing, returns batch_status 'in_progress'. "
        "If batch is submitted, checks OpenAI batch status and returns accordingly. "
        "If completed, returns records with SUCCESS/ERROR per document."
    ),
    responses={
        404: {
            "description": "Not Found – job_id does not exist",
            "content": {"application/json": {"example": {"detail": "Job 'abc-123' not found"}}},
        },
        500: {
            "description": "Internal Server Error – failed to fetch job",
            "content": {"application/json": {"example": {"detail": "Failed to fetch job tags"}}},
        },
    },
)
async def get_tags(job_id: str = Query(...)):
    job_svc = get_job_handling_service()

    try:
        result = await job_svc.get_job_tags(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch job tags: {e}",
        )

    status = result["status"]

    if status == JobStatus.PROCESSING:
        return BatchResponse(batch_status=BatchStatus.IN_PROGRESS)

    if status == JobStatus.CANCELLED:
        return BatchResponse(batch_status=BatchStatus.CANCELLED)

    if status == JobStatus.FAILED:
        return BatchResponse(batch_status=BatchStatus.FAILED)

    if status == JobStatus.BATCH_SUBMITTED:
        batch_id = result.get("batch_id")
        try:
            if batch_id and isinstance(batch_id, str):
                batch_response = await get_openai_tagging_service().get_batch_results(batch_id)

                if batch_response.batch_status in {
                    BatchStatus.VALIDATING,
                    BatchStatus.IN_PROGRESS,
                    BatchStatus.FINALIZING,
                }:
                    return BatchResponse(batch_status=BatchStatus.IN_PROGRESS)

                if batch_response.batch_status in {
                    BatchStatus.FAILED,
                    BatchStatus.EXPIRED,
                    BatchStatus.CANCELLING,
                    BatchStatus.CANCELLED,
                }:
                    return BatchResponse(batch_status=BatchStatus.FAILED)

                if batch_response.batch_status == BatchStatus.COMPLETED:
                    # Cache OpenAI results into job docs and mark job completed
                    try:
                        await job_svc.save_job_tags(job_id, batch_response.records or [])
                    except Exception as e:
                        raise HTTPException(
                            status_code=500,
                            detail=f"Failed to save batch results: {e}",
                        )
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to fetch batch results from OpenAI: {e}",
            )

        

    # status == COMPLETED (either just completed above, or was already completed)
    try:
        records = await job_svc.get_saved_job_tags(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch completed records: {e}",
        )

    return BatchResponse(
        batch_status=BatchStatus.COMPLETED,
        records=records,
    )


# ── Webhook ────────────────────────────────────────────────────────


@tag_controller.post(
    "/hook",
    summary="OpenAI batch-completion webhook",
    description=(
        "Receives webhook events from OpenAI.  On a `batch.completed` event "
        "it fetches the tagging results, saves them to the database, and "
        "forwards the tags to the configured callback URL."
    ),
    responses={
        200: {"description": "Event processed (or ignored)"},
        400: {"description": "Invalid webhook signature"},
        404: {"description": "No matching job found for the batch_id"},
        500: {"description": "Internal processing error"},
    },
)
async def hook(request: Request):
    body = await request.body()

    openai_svc = get_openai_tagging_service()
    job_svc = get_job_handling_service()

    # ── 1. Parse webhook event (verify signature, filter, extract batch_id)
    try:
        batch_id = openai_svc.parse_webhook_event(body, request.headers)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if batch_id is None:
        return

    # ── 2. Look up the job ────────────────────────────────────────
    try:
        job = await job_svc.get_job_by_batch_id(batch_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    job_id = str(job["_id"])

    # ── 5. Fetch results from OpenAI ──────────────────────────────
    try:
        batch_response = await openai_svc.get_batch_results(batch_id)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch batch results from OpenAI: {e}",
        )

    # ── 6. Save tags to DB ────────────────────────────────────────
    try:
        await job_svc.save_job_tags(job_id, batch_response.records or [])
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to save batch results: {e}",
        )

    # ── 7. Fetch saved records and forward to callback URL ────────
    try:
        records = await job_svc.get_saved_job_tags(job_id)
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch saved records: {e}",
        )

    payload = BatchResponse(
        batch_status=BatchStatus.COMPLETED,
        records=records,
    )

    if TAG_CALLBACK_URL:
        try:
            async with httpx.AsyncClient() as http_client:
                callback_response = await http_client.post(
                    TAG_CALLBACK_URL,
                    json={"job_id": job_id, **payload.model_dump(mode="json")},
                    timeout=30.0,
                )
                callback_response.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise HTTPException(
                status_code=500,
                detail=f"Callback URL returned error {e.response.status_code}: {e.response.text}",
            )
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to POST to callback URL: {e}",
            )

    return {"status": "ok", "job_id": job_id}
