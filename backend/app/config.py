"""Application settings, read from environment variables.

Secrets (JWT secret, field-encryption key, AI provider key) are only ever read
from the environment / a secrets manager - never hard-coded for production.
"""
from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    app_name: str = "AI Customer Intent & Hyperlocal Lead Intelligence"
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./leadintel.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-insecure-secret-change-me-in-production")
    jwt_ttl_minutes: int = int(os.getenv("JWT_TTL_MINUTES", "720"))
    # Dev mode returns verification / reset links in API responses because no
    # mail server is configured. MUST be false in production.
    dev_mode: bool = _env_bool("DEV_MODE", True)
    field_encryption_key: str = os.getenv("FIELD_ENCRYPTION_KEY", "")
    ai_provider: str = os.getenv("AI_PROVIDER", "heuristic")  # heuristic | anthropic
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
    enable_scheduler: bool = _env_bool("ENABLE_SCHEDULER", True)
    cors_origins: list[str] = field(
        default_factory=lambda: os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
    )
    scoring_version: str = "score-v1.0"
    extractor_version: str = "heuristic-extractor-1.0"
    reference_dataset_version: str = "pilot-postal-ref-2026.12"

    def fernet_key(self) -> bytes:
        if self.field_encryption_key:
            return self.field_encryption_key.encode()
        # Derive a deterministic dev key from the JWT secret (dev only).
        digest = hashlib.sha256(("fek:" + self.jwt_secret).encode()).digest()
        return base64.urlsafe_b64encode(digest)


settings = Settings()

# Commercial plans / usage limits (Phase 4 - commercial readiness)
PLANS: dict[str, dict] = {
    "pilot": {"label": "Pilot", "max_users": 5, "max_searches": 10, "runs_per_day": 50, "exports_per_month": 100},
    "growth": {"label": "Growth", "max_users": 20, "max_searches": 50, "runs_per_day": 300, "exports_per_month": 1000},
    "enterprise": {"label": "Enterprise", "max_users": 200, "max_searches": 500, "runs_per_day": 3000, "exports_per_month": 10000},
}

# Section 9.2 - initial weights are configurable hypotheses.
DEFAULT_SCORING_WEIGHTS: dict[str, float] = {
    "explicit_need": 30,
    "timeline": 20,
    "budget": 15,
    "specificity": 15,
    "recency": 10,
    "repeated_signals": 10,
}
