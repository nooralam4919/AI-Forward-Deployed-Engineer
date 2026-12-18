"""FastAPI application: POST /events, POST /answers, GET /healthz."""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import answers, auth
from app.database import SessionLocal, engine
from app.events import EventConflict, submit_event
from app.models import Company
from app.schemas import AnswerRequest, EventIn


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Demo credentials are generated on the server and kept out of git.
    # If the file is missing, auth endpoints answer 401 and /healthz still
    # works, which keeps container health checks useful.
    try:
        auth.load_credentials()
    except FileNotFoundError:
        pass
    yield


app = FastAPI(title="Synq AI pilot service", version="1.0.0", lifespan=lifespan)


def _company_id(company_code: str) -> int:
    with SessionLocal() as session:
        company = session.execute(
            select(Company).where(Company.code == company_code)
        ).scalar_one()
        return company.id


@app.get("/healthz")
def healthz():
    # Proves the process can actually reach the database, not just boot.
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/events")
def ingest_event(event: EventIn, credential=Depends(auth.require_feed)):
    company_id = _company_id(credential.company)
    try:
        status = submit_event(SessionLocal, company_id, event)
    except EventConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IntegrityError:
        # Extremely unlikely after the bounded retries above: many writers
        # raced on the same rows. Nothing was committed, so the caller can
        # safely resend the identical event.
        raise HTTPException(
            status_code=503,
            detail="concurrent write conflict; nothing was recorded, please resend the event",
        )
    return {
        "status": status,
        "document_id": event.document_id,
        "revision": event.revision,
    }


@app.post("/answers")
def create_answer(request: AnswerRequest, credential=Depends(auth.require_reader)):
    normalized = request.question.strip().lower()
    if normalized != answers.SUPPORTED_QUESTION:
        raise HTTPException(
            status_code=400,
            detail=(
                "unsupported question; this pilot only answers "
                "'What are the payment terms?'"
            ),
        )
    company_id = _company_id(credential.company)
    with SessionLocal() as session:
        return answers.answer_question(
            session, company_id, credential.role, request.supplier
        )
