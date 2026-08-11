"""Backend → Brain service ingest (signed JWT + HMAC)."""

from __future__ import annotations

from fastapi import APIRouter, Request, status

from brain_api.db import get_db_session
from brain_api.schemas import BrainIngestAck, BrainIngestEnvelope
from brain_api.security import verify_service_request
from brain_api.services.ingest_service import ingest_envelope

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.post("/events", status_code=status.HTTP_202_ACCEPTED, response_model=BrainIngestAck)
async def post_ingest_event(request: Request) -> BrainIngestAck:
    body = await request.body()
    verified = verify_service_request(request, body)
    envelope = BrainIngestEnvelope.model_validate_json(body)
    with get_db_session() as session:
        return await ingest_envelope(session, envelope=envelope, verified_producer=verified)
