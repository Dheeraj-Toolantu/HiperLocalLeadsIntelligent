"""AI-assisted keyword generation (FR-003). Heuristic generator with an optional LLM provider."""
from __future__ import annotations

import re

from . import ai_provider

INDUSTRIES = {
    "interior_design": {
        "label": "Interior design / home improvement",
        "synonyms": ["interior designer", "home interiors", "modular kitchen", "home renovation", "interior decorator",
                     "wardrobe design", "false ceiling", "turnkey interiors"],
        "negatives": ["jobs", "hiring", "course", "DIY tutorial", "internship", "vacancy"],
    },
    "real_estate": {
        "label": "Real estate",
        "synonyms": ["flat for sale", "2bhk", "3bhk", "property", "apartment", "resale flat", "rental flat", "new project"],
        "negatives": ["jobs", "hiring", "broker wanted", "course", "pg for boys"],
    },
    "automotive": {
        "label": "Automotive",
        "synonyms": ["car dealer", "used car", "car service", "test drive", "on-road price", "ev", "suv"],
        "negatives": ["jobs", "hiring", "mechanic course", "toy car"],
    },
    "education": {
        "label": "Education / coaching",
        "synonyms": ["coaching classes", "tuition", "exam preparation", "admission guidance", "online course", "institute"],
        "negatives": ["teacher jobs", "hiring", "vacancy", "faculty required"],
    },
    "travel": {
        "label": "Travel",
        "synonyms": ["tour package", "trip itinerary", "group tour", "travel agent", "holiday package", "honeymoon package"],
        "negatives": ["jobs", "hiring", "travel vlog", "travel blogger"],
    },
    "b2b": {
        "label": "B2B suppliers",
        "synonyms": ["supplier", "vendor", "manufacturer", "distributor", "bulk order", "quotation", "wholesale"],
        "negatives": ["jobs", "hiring", "franchise opportunity"],
    },
}

INTENT_TEMPLATES = ["looking for {o}", "need {o}", "recommend {o}", "{o} quotation", "planning {o}", "{o} near me"]
QUESTION_TEMPLATES = ["how much does {o} cost", "which {o} is reliable", "can anyone suggest {o}", "best {o} in {city}"]


def _clean(o: str) -> str:
    return re.sub(r"\s+", " ", o.strip().lower())


def heuristic_suggestions(description: str, offerings: list[str], industry: str, city: str | None) -> list[dict]:
    ind = INDUSTRIES.get(industry, INDUSTRIES["b2b"])
    offers = [_clean(o) for o in offerings if o.strip()]
    # Pull extra candidate offerings out of the description ("we do X, Y and Z")
    for chunk in re.split(r"[,.;]| and ", description.lower()):
        chunk = chunk.strip()
        for syn in ind["synonyms"]:
            if syn in chunk and syn not in offers:
                offers.append(syn)
    offers = offers[:6] or ind["synonyms"][:3]
    out: list[dict] = []
    seen: set[str] = set()

    def add(phrase: str, kind: str, group: str, why: str):
        p = _clean(phrase)
        if p and p not in seen:
            seen.add(p)
            out.append({"phrase": p, "kind": kind, "group": group, "rationale": why})

    for o in offers:
        group = o.title()
        for t in INTENT_TEMPLATES:
            add(t.format(o=o), "intent", group, "Explicit-need phrasing")
        for t in QUESTION_TEMPLATES:
            if "{city}" in t and not city:
                continue
            add(t.format(o=o, city=city or ""), "question", group, "Question pattern from people researching or comparing")
    for s in ind["synonyms"]:
        add(s, "synonym", "Synonyms", f"Common term in {ind['label']}")
    for n in ind["negatives"]:
        add(n, "negative", "Exclusions", "Usually indicates jobs, training or non-buyer content")
    return out


def generate(description: str, offerings: list[str], industry: str, city: str | None) -> dict:
    provider = ai_provider.get_provider()
    if provider is not None:
        try:
            items = provider.suggest_keywords(description, offerings, industry, city)
            if items:
                return {"provider": provider.name, "suggestions": items}
        except Exception as exc:  # fall back - never block the user on the AI provider
            return {"provider": "heuristic (AI provider failed: %s)" % type(exc).__name__,
                    "suggestions": heuristic_suggestions(description, offerings, industry, city)}
    return {"provider": "heuristic", "suggestions": heuristic_suggestions(description, offerings, industry, city)}
