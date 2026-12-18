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

## Open tenders

The **Open tenders** page lists public procurement notices for interior work, ranked by a fit score out of 100:
scope match (35), location against the business profile's service areas (25), time left to bid (20) and contract
value against the workspace's preferred range (20). Each score shows its factors. Deadline, estimated value, EMD,
reference number, authority and location are taken only from what the notice states; a missing deadline is
shown as "not stated" and flagged for review, never estimated. Out-of-scope notices (roads, medical supplies,
manpower, and any exclude terms you set) are skipped.

Tenders arrive from:

- **Tender sources in the registry.** Add an RSS, JSON API or webhook source with "Used for: Tender notices".
  Use RSS feeds that procurement portals publish, or a tender information service you subscribe to. Map its
  fields (`title`, `authority`, `reference_no`, `deadline`, `estimated_value`, `emd`, `location`) in the JSON
  API connector. Approved tender sources are checked every 12 hours, or on demand with "Check for new tenders".
- **CSV import**, for exports from portals whose terms allow it.
- **Manual entry**, for notices the team finds itself.

The team records a bid decision (shortlisted, preparing bid, submitted, won, lost, no bid), an owner and notes,
and can export the list to CSV. Portals that protect their listings with CAPTCHAs or logins are not scraped.

## Connecting real sources

Sign in as the platform administrator and open **Source registry → + Add source**. Each new source starts as
**pending**. Fill in the connection, use **Test connection** (a dry run that stores nothing), then record an
approval with your legal or platform-policy reference. Only then do saved searches collect from it.
Credentials are stored encrypted and never shown again.

| Connector | What it reads | What you need |
|---|---|---|
| RSS / Atom feed | Feeds that publishers offer for automated reading, e.g. [Google Alerts](https://www.google.com/alerts) set to "Deliver to: RSS feed". robots.txt is checked on every run. | Feed URLs (one per line). `{query}` in a URL is replaced by the search phrases. |
| Reddit (official Data API) | New posts in chosen subreddits that match the search phrases. | A "script" or "web" app at reddit.com/prefs/apps (client ID and secret), a descriptive User-Agent, and Reddit's approval for commercial use. |
| YouTube comments (Data API v3) | Recent videos for the search phrases and their public top-level comments. | An API key with YouTube Data API v3 enabled in Google Cloud Console. Default quota is 10,000 units a day; one run costs about 100 + 1 per video. |
| Facebook Page & Instagram (Meta Graph API) | Comments on your own Facebook Page and Instagram Business posts (your replies are skipped). Optionally, recent public Instagram posts for up to 30 hashtags a week. Belongs to one workspace; no other workspace can see or use it. | A Facebook Page linked to an Instagram Business account, a Meta developer app, and a Page access token with `pages_read_engagement`, `pages_read_user_content` and `instagram_manage_comments`. Hashtag search also needs Meta's "Instagram Public Content Access" app review. Meta offers no API for searching other people's posts or comments, and the app does not scrape Facebook or Instagram. |
| Licensed provider (JSON API) | Any social listening or data provider you hold a licence for. | Endpoint, auth style, and JSON paths for the results list and the ref / text / published_at / url fields. Supports cursor paging. |
| Provider push (signed webhook) | Items a licensed provider pushes to `POST /api/sources/{id}/webhook`. | A signing secret. Each request carries `X-LeadIntel-Signature: sha256=<HMAC-SHA256 of the raw body>`. |

All connectors share the same limits: an hourly request budget per source, a daily item quota, and a stop
(not a retry) on HTTP 401, 403 or 429. No connector looks up or guesses anyone's email address or phone
number. Contact details come only from people who submit the enquiry form with consent.

The database schema gained columns for source credentials and rate windows. A development SQLite database
created before this change should be recreated with `python -m app.seed --reset`.

## BRD traceability

| BRD | Where |
|---|---|
| FR-001 accounts, roles, tenant isolation | `routers/auth.py`, `routers/workspace.py`, `security.py` (role→permission map, every query scoped by tenant) |
| FR-002 business profile | Business profile page, `routers/workspace.py` |
| FR-003–005 AI keywords, controls, negatives | Keyword assistant, `services/keywords.py`, `routers/keywords.py` |
| FR-006 saved searches, FR-019 scheduling | Saved searches page, `routers/searches.py`, scheduler in `main.py` |
| FR-007 source governance, FR-024 source health | Sources & health page, `routers/sources.py`, `services/ingestion.py::source_eligibility`, `services/connectors.py` |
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

- All demo businesses, people and posts are **fictional** (`app/data/demo_corpus.py`). The Reddit, YouTube, RSS, JSON API and webhook connectors are tested against mocked HTTP responses (`tests/test_connectors.py`); each needs your own credentials and approvals before it returns live data.
- `reference/postal.py` is a small pilot dataset of Pune localities. Replace it with a licensed postal and geography dataset.
- Radius search uses haversine over locality centroids. PostGIS, and a Celery or RQ worker in place of the in-process scheduler, are the scale-up path.
