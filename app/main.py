"""FastAPI application entrypoint for the AI Customer Support Ticket Triage System."""

import csv
import io
import json
import logging
from pathlib import Path

from dotenv import load_dotenv

# Load environment variables from project root before importing modules that inspect configuration.
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .database import (
    clear_tickets,
    delete_ticket,
    get_db_path,
    get_stats,
    get_ticket,
    init_db,
    list_tickets,
    save_ticket,
)
from .engine import classify_one, get_ai_status
from .rules import CATEGORY_TEAM_MAP
from .schemas import TicketInput, TriageResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 2_500_000
MAX_CSV_BYTES = 2_000_000
MAX_CSV_ROWS = 100
EVAL_RESULTS_PATH = Path("data/evaluation_results.json")
EVAL_DATASET_PATH = Path("data/evaluation_20.csv")
SAMPLE_DATASET_PATH = Path("data/sample_tickets.csv")

app = FastAPI(
    title="AI Customer Support Ticket Triage System",
    version="2.0.0",
    description="Hybrid Gemini LLM + deterministic rules customer support ticket triage API.",
)

app.mount("/static", StaticFiles(directory="static"), name="static")
init_db()


@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    """Reject oversized payloads before parsing to protect server memory."""
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_REQUEST_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request payload exceeds the 2.5 MB limit."},
                )
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
    return await call_next(request)


@app.exception_handler(Exception)
async def safe_global_exception_handler(_request: Request, exc: Exception):
    """Ensure unhandled exceptions never leak stack traces, paths, or secrets."""
    logger.error("Unhandled server error: %s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred while processing your request."},
    )


@app.get("/", response_class=HTMLResponse)
def home():
    """Serve the single-page dark AI SaaS frontend."""
    index_path = Path("static/index.html")
    return index_path.read_text(encoding="utf-8")


@app.get("/health")
def health():
    """Return service health, AI configuration status, and security limits (no secrets)."""
    ai_status = get_ai_status()
    return {
        "status": "ok",
        "ai": ai_status,
        "database_path": Path(get_db_path()).name,
        "limits": {
            "max_csv_bytes": MAX_CSV_BYTES,
            "max_csv_rows": MAX_CSV_ROWS,
            "max_ticket_body_chars": 10000,
        },
        "routing_table": {cat.value: team.value for cat, team in CATEGORY_TEAM_MAP.items()},
    }


@app.post("/api/triage", response_model=TriageResponse)
def triage(ticket: TicketInput):
    """Classify a single ticket, apply deterministic safeguards, and save to SQLite."""
    result, source = classify_one(ticket)
    save_ticket(ticket, result, source)
    return {"results": [result], "source": source}


@app.post("/api/triage/csv", response_model=TriageResponse)
async def triage_csv(file: UploadFile = File(...)):
    """Validate and classify a CSV batch of customer support tickets (max 2 MB / 100 rows)."""
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a valid .csv file.")

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file must be smaller than 2 MB.")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="CSV file must be UTF-8 encoded text."
        ) from exc

    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="CSV file has no header row.")

        normalized_fields = {str(name).strip().lower() for name in reader.fieldnames if name}
        if not ({"body", "ticket", "message"} & normalized_fields):
            raise HTTPException(
                status_code=400,
                detail="CSV header must include a 'body' (or 'ticket') column.",
            )

        rows = list(reader)
    except csv.Error as exc:
        raise HTTPException(status_code=400, detail=f"Malformed CSV syntax: {exc}") from exc

    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {MAX_CSV_ROWS} ticket rows allowed per CSV upload.",
        )

    results = []
    sources = set()

    for idx, row in enumerate(rows, start=1):
        norm = {
            str(k).strip().lower(): (str(v) if v is not None else "")
            for k, v in row.items()
            if k is not None
        }
        body = norm.get("body") or norm.get("ticket") or norm.get("message") or ""
        if not body.strip():
            continue

        raw_ticket_id = (norm.get("ticket_id") or norm.get("id") or f"CSV-{idx:03d}").strip()
        raw_subject = norm.get("subject", "")
        try:
            ticket = TicketInput(
                ticket_id=raw_ticket_id[:80],
                subject=raw_subject[:300],
                body=body,
            )
        except ValidationError as exc:
            first_msg = exc.errors()[0].get("msg", "Invalid ticket content")
            raise HTTPException(
                status_code=400,
                detail=f"CSV row {idx} failed validation: {first_msg}",
            ) from exc

        result, source = classify_one(ticket)
        save_ticket(ticket, result, source)
        results.append(result)
        sources.add(source)

    if not results:
        raise HTTPException(
            status_code=400,
            detail="No non-empty ticket rows were found in the uploaded CSV.",
        )

    return {"results": results, "source": "batch: " + ", ".join(sorted(sources))}


@app.get("/api/tickets")
def tickets(
    q: str = "",
    category: str = "",
    priority: str = "",
    sentiment: str = "",
    needs_review: str = "",
    limit: int = 200,
):
    """List persisted tickets with optional search and enum filters."""
    return list_tickets(
        q=q,
        category=category,
        priority=priority,
        sentiment=sentiment,
        needs_review=needs_review,
        limit=limit,
    )


@app.get("/api/tickets/{ticket_ref}")
def ticket_detail(ticket_ref: str):
    """Retrieve a single stored ticket by numeric row ID or ticket_id."""
    record = get_ticket(ticket_ref)
    if not record:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return record


@app.delete("/api/tickets/{ticket_ref}")
def remove_ticket(ticket_ref: str):
    """Delete a single stored ticket by numeric row ID or ticket_id."""
    if not delete_ticket(ticket_ref):
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return {"status": "deleted", "ticket_ref": ticket_ref}


@app.delete("/api/tickets")
def remove_all_tickets():
    """Clear all stored tickets from SQLite."""
    clear_tickets()
    return {"status": "cleared"}


@app.get("/api/stats")
def stats():
    """Return aggregated ticket analytics and recent activity."""
    return get_stats()


@app.get("/api/evaluation")
def evaluation_report():
    """Return measured evaluation results (never fabricated) and dataset metadata."""
    eval_rows = []
    if EVAL_DATASET_PATH.exists():
        with EVAL_DATASET_PATH.open(encoding="utf-8-sig") as f:
            eval_rows = list(csv.DictReader(f))

    sample_count = 0
    if SAMPLE_DATASET_PATH.exists():
        with SAMPLE_DATASET_PATH.open(encoding="utf-8-sig") as f:
            sample_count = sum(1 for _ in csv.DictReader(f))

    measured_report = None
    if EVAL_RESULTS_PATH.exists():
        try:
            measured_report = json.loads(EVAL_RESULTS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            measured_report = None

    return {
        "has_measured_results": measured_report is not None,
        "measured_results": measured_report,
        "datasets": {
            "evaluation_file": str(EVAL_DATASET_PATH).replace("\\", "/"),
            "evaluation_ticket_count": len(eval_rows),
            "synthetic_sample_file": str(SAMPLE_DATASET_PATH).replace("\\", "/"),
            "synthetic_sample_count": sample_count,
        },
        "preview_examples": [
            {
                "ticket_id": r.get("ticket_id", ""),
                "subject": r.get("subject", ""),
                "body": r.get("body", ""),
                "expected_category": r.get("expected_category", ""),
                "expected_priority": r.get("expected_priority", ""),
                "expected_sentiment": r.get("expected_sentiment", ""),
                "expected_team": r.get("expected_team", ""),
                "notes": r.get("notes", ""),
            }
            for r in eval_rows[:6]
        ],
    }
