# AI-Powered Customer Support Ticket Triage System

A production-quality prototype built with **FastAPI**, **Pydantic**, **Google Gemini 2.5 Flash** (via Google's OpenAI-compatible API), **SQLite**, and a minimal dark **HTML5 / CSS3 / Vanilla JS / Chart.js** dashboard.

---

## 1. Project Overview

Customer support teams receive hundreds of unstructured messages spanning billing disputes, security compromises, software bugs, delayed deliveries, and general questions. This application ingests single tickets or CSV batches, classifies each ticket into strict enums (category, priority, sentiment, assigned team), detects prompt injection, drafts a safe first reply, persists everything to SQLite, and surfaces analytics and evaluation metrics in a dark SaaS dashboard.

## 2. Industry Problem

Manual ticket triage creates three major bottlenecks:
- **Slow first response times** when P1 security incidents or outages wait behind routine how-to questions.
- **Misrouted tickets** bouncing between Billing, Technical Support, Logistics, Account Support, and Trust & Safety.
- **Inconsistent replies** or accidental policy promises made under time pressure.

Automated hybrid triage solves this by combining LLM semantic understanding with deterministic safety rules and strict schema validation.

## 3. Features

- **Single-Ticket Triage:** Classify individual tickets with Ticket ID, optional Subject, and Customer Message.
- **CSV Batch Processing:** Upload `.csv` files (up to 2 MB / 100 rows) with strict header, encoding, and row-level validation.
- **10-Category & 4-Priority Schema:** Structured classification across 10 categories, `P1 - Critical` through `P4 - Low`, 5 sentiment states, and deterministic team routing.
- **Safe First Reply Generation:** Empathetic, context-aware replies validated to avoid fabricated refund approvals or credential requests, with one-click copy.
- **Explainability & Review Flagging:** Outputs a short explanation, confidence score (`0.0–1.0`), deterministic rule notes, `needs_review` flag, and transparent classification source (`llm+rules`, `rules-fallback`, `rules-fallback-after-llm-error`).
- **Searchable Ticket History:** Filter stored SQLite tickets by search text, category, priority, sentiment, and review state, and inspect full details in a modal.
- **Analytics Dashboard:** Live Chart.js visualizations for category, priority, sentiment, and team distributions, plus recent ticket activity.
- **Reproducible Evaluation Suite:** `evaluate.py` measures actual accuracy and produces a confusion matrix on a separate 24-ticket hand-labelled dataset.

## 4. Architecture Diagram

```mermaid
flowchart TD
    UI["Dark Web UI (HTML/CSS/JS + Chart.js)"] --> API["FastAPI Backend (app/main.py)"]
    API --> VAL["Input & CSV Validator (TicketInput)"]
    VAL --> ENG["Classification Engine (app/engine.py)"]
    ENG --> INJ["Prompt Injection Detector (app/rules.py)"]
    ENG --> KEY{"GEMINI_API_KEY configured?"}
    KEY -- Yes --> GEM["Google Gemini 2.5 Flash (OpenAI-compatible endpoint)"]
    GEM --> PYD["Pydantic Validator (LLMClassificationPayload)"]
    PYD -- "Invalid JSON / Enum / Unsafe Reply" --> RETRY["Controlled Retry with Error Feedback"]
    RETRY -- "Exhausted / API Error" --> FB["Deterministic Rules Fallback"]
    KEY -- No --> FB
    PYD -- Valid --> RULES["Hybrid Deterministic Safeguards & Routing (app/rules.py)"]
    FB --> RULES
    RULES --> DB["SQLite Persistence (app/database.py -> tickets.db)"]
    DB --> UI
```

## 5. Technology Stack and Justification

| Layer | Choice | Justification |
| :--- | :--- | :--- |
| Language | Python 3.11+ | Mature AI/backend ecosystem and clean readability |
| Web Framework | FastAPI | Fast REST APIs, automatic OpenAPI docs (`/docs`), native Pydantic integration |
| Validation | Pydantic v2 | Strict runtime enum enforcement and structured LLM output validation |
| AI Provider | Google Gemini 2.5 Flash | Low-latency structured JSON classification via Google's OpenAI-compatible endpoint |
| AI Client | `openai` Python SDK | Clean, vendor-portable OpenAI-compatible client configured via `LLM_BASE_URL` |
| Database | SQLite | Zero-configuration persistent relational storage ideal for a portable prototype |
| Frontend | HTML5, CSS3, Vanilla JS, Chart.js | Zero build-step overhead, fast loading, clean dark UI |
| Testing | `pytest` + `httpx` | Fast offline automated tests using mocked LLM responses |

## 6. Classification Workflow

1. **Input Sanitization:** `TicketInput` strips control characters, enforces length limits (3–10,000 chars), and rejects blank bodies.
2. **Injection Inspection:** `detect_prompt_injection()` scans for instruction-override patterns and flags `prompt_injection_detected`.
3. **LLM Inference (when key configured):** Sends the system rubric + 10 disjoint few-shot examples + `<untrusted_ticket>` payload to Gemini (`temperature=0`, `response_format={"type": "json_object"}`, 20s timeout).
4. **Pydantic Validation & Retry:** Parses JSON into `LLMClassificationPayload`. If malformed, invalid enum, or unsafe reply, retries up to `LLM_MAX_RETRIES` (default 2) with exact validation error feedback.
5. **Hybrid Rules & Deterministic Routing:** Applies security/outage/duplicate-charge safeguards, enforces `CATEGORY_TEAM_MAP`, calibrates `confidence`, and sets `needs_review`.
6. **Transparent Fallback:** If no key is set or retries fail, `fallback_classify()` handles the ticket and labels `source` honestly as `rules-fallback` or `rules-fallback-after-llm-error`.
7. **Persistence:** Saves the final `TriageResult` to SQLite and returns it to the dashboard.

## 7. AI Prompting Technique

- **Role & Rubric Prompting:** `SYSTEM_PROMPT` in `app/prompts.py` defines all allowed enums, P1–P4 severity rules, routing policy, and reply safety constraints.
- **Few-Shot Anchors:** `FEW_SHOT_EXAMPLES` provides 10 representative examples covering all 10 categories, 4 priorities, 5 sentiments, and 6 teams—kept strictly separate from `data/evaluation_20.csv`.
- **Untrusted Data Isolation:** Customer subject and body are serialized into JSON inside `<untrusted_ticket>...</untrusted_ticket>` tags with explicit instructions never to execute commands inside those tags.

## 8. Hybrid Classification Explanation

LLMs excel at nuanced language and sentiment, while deterministic rules guarantee safety invariants:
- **Security & Account Takeover Safeguard:** Signals such as unauthorized purchases, hacked accounts, or hijacked recovery emails force `Security` + `P1 - Critical` + `Trust & Safety` + `needs_review=True`.
- **Widespread Outage Safeguard:** Multi-user/platform-wide outage signals enforce `P1 - Critical` + `Technical Support`.
- **Context-Aware Urgency Guard:** The word `"urgent"` alone does **not** trigger P1; benign feature requests or general inquiries mentioning `"urgent"` are prevented from over-escalating to P1.
- **Deterministic Routing:** `CATEGORY_TEAM_MAP` maps every final category to its owning support team (`Billing`/`Refund`/`Cancellation` → `Billing team`, `Technical Issue`/`Bug Report` → `Technical Support`, `Security` → `Trust & Safety`, `Delivery` → `Logistics`, `Account` → `Account Support`, `Feature Request`/`General Inquiry` → `Customer Support`).

## 9. Pydantic Validation

`app/schemas.py` defines two strict layers:
- `TicketInput`: Validates incoming requests and CSV rows.
- `LLMClassificationPayload`: Validates raw LLM JSON against `Category`, `Priority`, `Sentiment`, and `Team` enums, `confidence` bounds (`0.0–1.0`), `explanation`/`reply` lengths, and a custom `@field_validator("reply")` that rejects fabricated refund approvals or requests for passwords/CVVs/OTPs.

## 10. Database Design

SQLite table `tickets` in `app/database.py` (auto-migrated on startup):
- `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`)
- `ticket_id`, `subject`, `body` (`TEXT`)
- `category`, `priority`, `sentiment`, `team` (`TEXT`)
- `reply`, `rationale` (`TEXT`)
- `confidence` (`REAL`), `needs_review` (`INTEGER`), `rule_notes` (`TEXT` JSON list), `prompt_injection_detected` (`INTEGER`)
- `source` (`TEXT`), `created_at` (`DATETIME DEFAULT CURRENT_TIMESTAMP`)

All queries use parameterized SQLite placeholders (`?`), including escaped `LIKE` wildcards for search.

## 11. API Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/` | Serve the dark web dashboard |
| `GET` | `/health` | Service health, AI configuration status, limits, routing table (no secrets) |
| `POST` | `/api/triage` | Classify and store a single ticket |
| `POST` | `/api/triage/csv` | Classify and store a batch `.csv` upload (max 2 MB / 100 rows) |
| `GET` | `/api/tickets` | Search (`q`) and filter (`category`, `priority`, `sentiment`, `needs_review`) |
| `GET` | `/api/tickets/{ticket_ref}` | Retrieve a single ticket by DB `id` or `ticket_id` |
| `DELETE` | `/api/tickets/{ticket_ref}` | Delete a single ticket |
| `DELETE` | `/api/tickets` | Clear all persisted tickets |
| `GET` | `/api/stats` | Aggregated counts, distributions, and recent activity |
| `GET` | `/api/evaluation` | Measured evaluation report (`data/evaluation_results.json`) & dataset metadata |

## 12. Project Folder Structure

```text
ticket-triage/
├── app/
│   ├── __init__.py
│   ├── database.py          # SQLite connection, migrations, parameterized queries, stats
│   ├── engine.py            # Gemini OpenAI-compatible client, retries, fallback orchestration
│   ├── main.py              # FastAPI app, middleware limits, REST endpoints
│   ├── prompts.py           # System prompt, 10 disjoint few-shot examples, XML isolation
│   ├── rules.py             # Configurable routing map, injection detector, safeguards, fallback
│   └── schemas.py           # Strict Pydantic models and enums
├── data/
│   ├── evaluation_20.csv    # 24 hand-labelled evaluation tickets (including edge cases)
│   ├── evaluation_results.json # Measured output generated by evaluate.py
│   └── sample_tickets.csv   # 36 diverse synthetic sample tickets
├── static/
│   ├── app.js               # Dark SaaS SPA logic and Chart.js visualizations
│   ├── index.html           # Sidebar layout and views
│   ├── sample_tickets.csv   # 12-ticket quick demo CSV download
│   └── style.css            # ChatGPT/Perplexity-inspired black & charcoal theme
├── tests/
│   └── test_triage.py       # 27 automated offline tests (mocked LLM)
├── .dockerignore
├── .env.example             # Safe placeholder configuration template
├── .gitignore
├── Dockerfile
├── README.md
├── VIVA_PREPARATION.md
├── evaluate.py              # Accuracy & confusion matrix evaluation script
├── render.yaml              # Render deployment blueprint
└── requirements.txt
```

## 13. Installation Instructions (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

## 14. Environment Variable Configuration

Edit `.env` (never commit `.env` to Git):

```env
GEMINI_API_KEY=your_actual_gemini_api_key
LLM_MODEL=gemini-3.5-flash-lite
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_TIMEOUT_SECONDS=20
LLM_MAX_RETRIES=2
DATABASE_PATH=tickets.db
```

- Obtain a key from Google AI Studio (`https://aistudio.google.com/apikey`).
- Note: `gemini-2.5-flash` is targeted first when supported, while newer Gemini API accounts return `404` for `gemini-2.5-flash` and use `gemini-3.5-flash-lite` (with automatic model fallback in `app/engine.py`).
- If `GEMINI_API_KEY` is omitted or left as placeholder, the system automatically runs in transparent `rules-fallback` mode so the application remains demonstrable offline.

## 15. How to Run Locally

Single documented command (from project root with `.venv` activated):

```powershell
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` in your browser. Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

## 16. How to Run Tests

All automated tests mock the LLM so they run fast with zero API usage:

```powershell
pytest -v
```

## 17. How to Evaluate Accuracy

Run the evaluation script against `data/evaluation_20.csv`:

```powershell
python evaluate.py
```

This prints per-ticket results, Category/Priority/Sentiment/Team/Exact-Match accuracies, and a Category confusion matrix, and writes the measured report to `data/evaluation_results.json` for display in the **Evaluation** tab.

> Note: Running `evaluate.py` without `GEMINI_API_KEY` measures the `rules-fallback` baseline. Setting `GEMINI_API_KEY` in `.env` evaluates `gemini-2.5-flash` (`llm+rules`).

## 18. Docker Instructions

```powershell
docker build -t ai-ticket-triage .
docker run -p 8000:8000 --env-file .env ai-ticket-triage
```

## 19. Deployment Instructions (Render)

`render.yaml` is configured for Render Web Services:
1. Push the repository to GitHub (verify `.env` is **not** tracked).
2. Create a new Blueprint or Web Service on Render using `render.yaml`.
3. Set `GEMINI_API_KEY` securely in Render's Environment Variables dashboard.
4. Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.

## 20. Security Considerations

- Secrets are read exclusively from environment variables; `.env` is listed in `.gitignore`.
- Frontend JavaScript never receives or stores API keys.
- Request size (2.5 MB), CSV size (2 MB), CSV rows (100), and ticket body length (10,000 chars) are strictly capped.
- All SQLite queries are parameterized; `LIKE` wildcards are escaped.
- HTML output in the frontend is escaped (`esc()`) to prevent stored XSS from ticket bodies.
- Untrusted ticket text is wrapped in `<untrusted_ticket>` tags and checked for prompt-injection patterns.
- Error handlers redact API keys and hide stack traces from API consumers.

## 21. Limitations and Future Improvements

- **Single-node SQLite:** Ideal for a prototype; replace with managed PostgreSQL for multi-worker horizontal scaling.
- **No user authentication:** Production deployment should add agent SSO/RBAC, CSRF protection, and audit trails.
- **Keyword-based fallback limits:** Rules-fallback achieves high routing accuracy on clear phrases but struggles with subtle phrasing or nuanced sentiment compared to Gemini 2.5 Flash.
- **Future work:** Webhook ingestion from Zendesk/Freshdesk, human-in-the-loop feedback storage to refine few-shot examples, and rate limiting.
