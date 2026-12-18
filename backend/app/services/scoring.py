"""Explainable lead scoring (FR-013, section 9.2 / 9.3).

The score is a *ranking aid* (0-100), not a probability of purchase.
Weights are configurable per workspace and versioned for reproducibility.
"""
from __future__ import annotations

from datetime import datetime

from ..config import DEFAULT_SCORING_WEIGHTS, settings

FACTOR_LABELS = {
    "explicit_need": "Explicit stated need",
    "timeline": "Buying / service timeline",
    "budget": "Budget / quotation signal",
    "specificity": "Specificity of requirement",
    "recency": "Recency",
    "repeated_signals": "Relevant repeated public signals",
}

WEAK_SIGNAL_CAP = 35  # guardrail: engagement never outweighs an explicit stated need
RECENCY_HALF_LIFE_DAYS = 3.0


def label_for(score: int) -> str:
    if score >= 80:
        return "Very high"
    if score >= 60:
        return "High"
    if score >= 40:
        return "Researching"
    return "Low"


def score_lead(ex: dict, loc: dict, published_at: datetime | None, now: datetime, related_count: int,
               weights: dict | None = None) -> dict:
    w = dict(DEFAULT_SCORING_WEIGHTS)
    if weights:
        w.update({k: float(v) for k, v in weights.items() if k in w})
    total_w = sum(w.values()) or 1.0
    cat = ex["intent_category"]

    f: dict[str, tuple[float, str]] = {}
    need = {"time_bound": 1.0, "explicit": 1.0, "quote": 0.6, "comparison": 0.5, "research": 0.25, "weak": 0.05}[cat]
    f["explicit_need"] = (need, {
        "time_bound": "Author directly requests the product/service",
        "explicit": "Author directly requests the product/service",
        "quote": "Asks for price/quote - implies a need but not an explicit request",
        "comparison": "Comparing providers - considering a purchase",
        "research": "Exploring the category; no clear requirement",
        "weak": "Engagement only - weak signal",
    }[cat])
    if ex["timeline"]:
        f["timeline"] = (1.0 if ex["near_term"] else 0.6, f"Stated timeline: '{ex['timeline']}'" + (" (near-term)" if ex["near_term"] else ""))
    else:
        f["timeline"] = (0.0, "No timeline stated (not inferred)")
    if ex["budget"]:
        f["budget"] = (1.0, f"Budget stated: {ex['budget']}")
    elif cat == "quote":
        f["budget"] = (0.7, "Explicit quote / price request")
    else:
        f["budget"] = (0.0, "No budget or quote request stated")
    n_specs = len(ex["requirement_details"])
    spec = min(1.0, 0.3 * n_specs + (0.25 if ex["product_service"] else 0.0))
    f["specificity"] = (spec, f"{n_specs} specific detail(s)" + (f"; product/service: {ex['product_service']}" if ex["product_service"] else ""))
    if published_at:
        age_days = max(0.0, (now - published_at).total_seconds() / 86400)
        rec = 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)
        f["recency"] = (rec, f"Published {age_days:.1f} day(s) ago")
    else:
        f["recency"] = (0.3, "Source timestamp unavailable")
    rep = min(1.0, 0.5 * related_count)  # capped contribution
    f["repeated_signals"] = (rep, f"{related_count} related public signal(s) from the same public reference (capped)")

    factors = []
    raw = 0.0
    for key, (val, why) in f.items():
        pts = w[key] * val
        raw += pts
        factors.append({"factor": key, "label": FACTOR_LABELS[key], "weight": round(w[key] / total_w * 100, 1),
                        "value": round(val, 2), "points": round(pts / total_w * 100, 1), "explanation": why})
    score = int(round(raw / total_w * 100))
    guardrails = []
    if cat == "weak" and score > WEAK_SIGNAL_CAP:
        score = WEAK_SIGNAL_CAP
        guardrails.append(f"Weak engagement signal capped at {WEAK_SIGNAL_CAP}")

    # Overall confidence from extraction + location quality
    review_reasons = list(loc.get("review_reasons", []))
    if ex["intent_confidence"] == "low":
        review_reasons.append("Low-confidence intent classification")
    if not ex["product_service"]:
        review_reasons.append("Product/service not identified")
    if ex["intent_confidence"] == "high" and ex["product_service"] and loc.get("location_confidence") in ("high", "medium"):
        confidence = "high" if loc.get("location_confidence") == "high" else "medium"
    elif ex["intent_confidence"] == "low":
        confidence = "low"
    else:
        confidence = "medium"
    if confidence == "low":
        review_reasons.append("Low overall confidence")

    top = sorted(factors, key=lambda x: -x["points"])[:3]
    explanation = (f"Ranking estimate {score}/100 ({label_for(score)}) - not a purchase probability. "
                   + "Main drivers: " + "; ".join(f"{t['label']} +{t['points']}" for t in top if t["points"] > 0) + ".")
    if guardrails:
        explanation += " " + " ".join(guardrails) + "."

    return {
        "score": score,
        "score_label": label_for(score),
        "confidence": confidence,
        "score_factors": factors,
        "score_explanation": explanation,
        "scoring_version": settings.scoring_version,
        "weights_used": w,
        "needs_human_review": bool(review_reasons),
        "review_reasons": sorted(set(review_reasons)),
    }
