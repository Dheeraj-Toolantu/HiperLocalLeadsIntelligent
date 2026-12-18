from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from .config import settings
from .db import Base, SessionLocal, engine
from .models import SavedSearch, utcnow
from .routers import admin, auth, compliance, dashboard, keywords, leads, public, searches, sources, tenders, workspace
from .services import ingestion

# Logs carry ids and counts only - never post content or contact details.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("leadintel")


def scheduler_tick() -> int:
    """FR-018: run due scheduled searches (within source quotas and plan limits)."""
    ran = 0
    with SessionLocal() as db:
        due = db.scalars(select(SavedSearch).where(SavedSearch.schedule_hours.is_not(None),
                                                   SavedSearch.next_run_at <= utcnow())).all()
        for s in due:
            try:
                run = ingestion.run_search(db, s, "scheduled")
                db.commit()
                ran += 1
                log.info("scheduled run search=%s run=%s stats=%s", s.id, run.id, run.stats)
            except Exception:
                db.rollback()
                log.exception("scheduled run failed search=%s", s.id)
        # tender finder: refresh each active workspace every 12 hours when a tender source is eligible
        from .models import Tenant
        from .services import tenders as tender_svc
        if any(ingestion.source_eligibility(src)[0] for src in tender_svc.tender_sources(db)):
            for tenant in db.scalars(select(Tenant).where(Tenant.status == "active")).all():
                if tenders.due_for_refresh(tenant, utcnow()):
                    try:
                        res = tender_svc.refresh(db, tenant, "scheduled")
                        db.commit()
                        log.info("tender refresh tenant=%s totals=%s", tenant.id, res["totals"])
                    except Exception:
                        db.rollback()
                        log.exception("tender refresh failed tenant=%s", tenant.id)
        # daily retention purge piggybacks on the scheduler
        n = ingestion.purge_expired(db)
        db.commit()
        if n:
            log.info("retention de-identified=%s", n)
    return ran


def _scheduler_loop(stop: threading.Event):
    while not stop.wait(60):
        try:
            scheduler_tick()
        except Exception:
            log.exception("scheduler tick failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    stop = threading.Event()
    if settings.enable_scheduler:
        threading.Thread(target=_scheduler_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan,
              description="AI Customer Intent & Hyperlocal Lead Intelligence Platform API")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Export-Rows", "X-Export-Excluded", "Content-Disposition"])

for r in (auth, workspace, keywords, searches, leads, sources, tenders, compliance, dashboard, admin, public):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "time": utcnow().isoformat() + "Z", "ai_provider": settings.ai_provider}


@app.middleware("http")
async def timing(request, call_next):
    t0 = time.time()
    resp = await call_next(request)
    resp.headers["X-Response-Time-ms"] = str(int((time.time() - t0) * 1000))
    return resp
