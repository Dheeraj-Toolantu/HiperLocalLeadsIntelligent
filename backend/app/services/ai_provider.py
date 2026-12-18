"""Optional approved LLM provider (BRD section 15 - "Approved LLM/API provider; validate output").

Enabled with AI_PROVIDER=anthropic and Anthropic credentials (ANTHROPIC_API_KEY
or an `ant auth login` profile). When disabled or failing, the deterministic
heuristic engine is used. LLM output is always validated: every extracted
value must be supported by a verbatim evidence span from the source text,
otherwise it is dropped to null (BRD section 18 - AI hallucination risk).
"""
from __future__ import annotations

import json

from ..config import settings

KEYWORD_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "phrase": {"type": "string"},
                    "kind": {"type": "string", "enum": ["intent", "synonym", "question", "negative"]},
                    "group": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                "required": ["phrase", "kind", "group", "rationale"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["suggestions"],
    "additionalProperties": False,
}

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "intent_category": {"type": "string", "enum": ["time_bound", "explicit", "quote", "comparison", "research", "weak"]},
        "intent_evidence": {"type": "string"},
        "budget": {"type": ["string", "null"]},
        "budget_evidence": {"type": ["string", "null"]},
        "timeline": {"type": ["string", "null"]},
        "timeline_evidence": {"type": ["string", "null"]},
    },
    "required": ["intent_category", "intent_evidence", "budget", "budget_evidence", "timeline", "timeline_evidence"],
    "additionalProperties": False,
}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self):
        import anthropic  # imported lazily so the dependency is optional

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = settings.anthropic_model

    def _call(self, system: str, user: str, schema: dict) -> dict:
        resp = self.client.beta.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("AI provider declined the request")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return json.loads(text)

    def suggest_keywords(self, description: str, offerings: list[str], industry: str, city: str | None) -> list[dict]:
        system = ("You help a local business find public posts where people express a need for its products or services. "
                  "Suggest short search phrases people actually write (explicit needs, questions, synonyms) and negative "
                  "keywords that indicate jobs, training, DIY or other non-buyer content. Never suggest phrases that target "
                  "private data, specific individuals or sensitive personal attributes.")
        user = (f"Industry: {industry}\nCity: {city or 'not specified'}\nOfferings: {', '.join(offerings)}\n"
                f"Business description: {description}\nReturn 15-30 suggestions.")
        data = self._call(system, user, KEYWORD_SCHEMA)
        return [s for s in data.get("suggestions", []) if 2 <= len(s["phrase"]) <= 80][:40]

    def refine_extraction(self, text: str) -> dict:
        system = ("Classify the buying intent of a short public post and extract budget and timeline ONLY if explicitly "
                  "stated. Every evidence field must be an exact substring of the post. Use null when not stated; never infer.")
        return self._call(system, f"Post:\n{text}", EXTRACTION_SCHEMA)


_provider = None
_provider_checked = False


def get_provider():
    global _provider, _provider_checked
    if settings.ai_provider != "anthropic":
        return None
    if not _provider_checked:
        _provider_checked = True
        try:
            _provider = AnthropicProvider()
        except Exception:
            _provider = None
    return _provider


def validated_refinement(text: str, heuristic: dict) -> dict:
    """Optionally refine the heuristic extraction with the LLM, keeping only evidence-backed values."""
    provider = get_provider()
    if provider is None:
        return heuristic
    try:
        r = provider.refine_extraction(text)
    except Exception:
        return heuristic
    out = dict(heuristic)
    low = text.lower()
    if r.get("intent_evidence") and r["intent_evidence"].lower() in low:
        out["intent_category"] = r["intent_category"]
    for key in ("budget", "timeline"):
        ev = r.get(f"{key}_evidence")
        if r.get(key) and ev and ev.lower() in low:
            out[key] = r[key]
        elif not r.get(key) and not heuristic.get(key):
            out[key] = None
    out["model_version"] = f"{settings.extractor_version}+{provider.name}:{provider.model}"
    return out
