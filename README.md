# AI Customer Intent & Hyperlocal Lead Intelligence Platform

A working pilot of the BRD *"AI Customer Intent & Hyperlocal Lead Intelligence Platform" v1.0*
(pilot: interior design, Pune). It finds **permitted** public and voluntarily submitted demand
signals, classifies intent, extracts the requirement and location, validates PIN codes against an
approved reference dataset, scores each lead with an explainable model, and routes it through
human review, export and compliance controls.

| Layer | Stack |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2 (SQLite by default, PostgreSQL via `DATABASE_URL`), JWT auth, Fernet field encryption |
| Frontend | React 18 + TypeScript + Vite, plain CSS, accessible SVG charts with table views |
| AI | Deterministic heuristic engine by default; optional Claude provider (`AI_PROVIDER=anthropic`), whose outputs are only accepted when backed by verbatim evidence spans |

Screenshots of every screen are in [`docs/screenshots/`](docs/screenshots).

## Quick start

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m app.seed --reset          # fictional demo tenant, sources and leads
uvicorn app.main:app --port 8000
```

```bash
cd frontend
npm install
npm run dev                          # http://localhost:5173 (proxies /api to :8000)
```

Run the tests (unit + BRD §17 acceptance criteria):

```bash
cd backend && python -m pytest -q
```

### Demo accounts (password `Demo@12345`)

| Email | Role |
|---|---|
| owner@wakadinteriors.example.com | Business owner / account admin |
| research@wakadinteriors.example.com | Researcher / operator |
| marketing@wakadinteriors.example.com | Marketing user |
| compliance@wakadinteriors.example.com | Compliance reviewer |
| admin@platform.example.com | Platform administrator |
| owner@other.example.com | Second tenant (used to show tenant isolation) |

Public pages (no login): `/enquiry/<tenant-slug>` consented enquiry form and `/opt-out`.

### Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./leadintel.db` | Use `postgresql+psycopg2://…` in production |
| `JWT_SECRET` | dev value | **Must** be set in production |
| `FIELD_ENCRYPTION_KEY` | derived from secret | Fernet key for volunteered contact data and DSR identifiers |
| `DEV_MODE` | `true` | Returns email-verification / reset tokens in API responses instead of sending email |
| `AI_PROVIDER` | `heuristic` | `anthropic` to use Claude (needs Anthropic credentials) |
| `ENABLE_SCHEDULER` | `true` | Runs scheduled searches, source health refresh and retention purge |

## BRD traceability

| BRD | Where |
|---|---|
| FR-001 accounts, roles, tenant isolation | `routers/auth.py`, `routers/workspace.py`, `security.py` (role→permission map, every query scoped by tenant) |
| FR-002 business profile | Business profile page, `routers/workspace.py` |
| FR-003–005 AI keywords, controls, negatives | Keyword assistant, `services/keywords.py`, `routers/keywords.py` |
| FR-006 saved searches, FR-019 scheduling | Saved searches page, `routers/searches.py`, scheduler in `main.py` |
| FR-007 source governance, FR-024 source health | Sources & health page, `routers/sources.py`, `services/ingestion.py::source_eligibility` |
| FR-008 ingestion metadata, dead-letter | `services/ingestion.py`, `IngestionError` model |
| FR-009–010 intent + requirement extraction | `services/extraction.py` (budget/timeline only when explicit) |
| FR-011–013 location extraction, PIN validation, radius | `services/location.py`, `reference/postal.py`, demand map |
| FR-014 explainable scoring (30/20/15/15/10/10) | `services/scoring.py`, Score tab in lead detail, Team & plan weights |
| FR-015 evidence view, FR-016 dedup | Lead detail Evidence/History tabs |
| FR-017–018 review outcomes, notes, owners | Lead detail Manage tab, `routers/leads.py` |
| FR-020 CSV/XLSX export with source & consent metadata | Lead inbox export buttons |
| FR-021 dashboard | Dashboard page, `routers/dashboard.py` |
| FR-022 suppression / opt-out / DSR | Compliance page, public opt-out, `routers/compliance.py` |
| FR-023 audit trail | Compliance → Audit log |
| Feedback loop (visible, reversible) | Feedback & tuning page |
| §17 acceptance criteria | `backend/tests/test_acceptance.py` |

## Prohibited capabilities, enforced in code

- Only sources with **approved** permission, a legal basis reference and a future review date are queried; pending, expired or revoked sources are skipped and the reason is logged.
- The RSS connector checks `robots.txt`; there is no login bypass, CAPTCHA solving, proxy rotation or private-group access.
- A public post is **not** treated as consent: outreach exports include only volunteered contacts with consent, or business contact points, and exclude suppressed and opted-out people.
- PIN codes are never guessed. A PIN that is not in the approved reference dataset stays "unverified", and an ambiguous locality is left out of radius views.
- No sensitive attributes are inferred or used in scoring.

## Pilot limitations

- All demo businesses, people and posts are **fictional** (`app/data/demo_corpus.py`). Before live use, connect real licensed or permitted sources through the source registry.
- `reference/postal.py` is a small pilot dataset of Pune localities. Replace it with a licensed postal and geography dataset.
- Radius search uses haversine over locality centroids. PostGIS, and a Celery or RQ worker in place of the in-process scheduler, are the scale-up path.
