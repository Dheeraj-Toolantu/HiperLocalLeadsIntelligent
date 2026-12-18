"""Intent classification and requirement extraction (FR-008, FR-009, section 9.1).

The default extractor is deterministic and evidence-bound: every extracted
field carries the exact text span that supports it. Budget and timeline are
only populated when explicitly stated; otherwise they are null (BRD 12, 18).
An optional LLM provider (services/ai_provider.py) can refine the result, but
its output is validated against the same evidence-span rule.
"""
from __future__ import annotations

import re

INTENT_CATEGORIES = {
    "time_bound": "Time-bound requirement",
    "explicit": "Explicit requirement",
    "quote": "Budget / quotation enquiry",
    "comparison": "Purchase / service comparison",
    "research": "General research",
    "weak": "Weak engagement signal",
}

_EXPLICIT = re.compile(
    r"\b(looking for|look for|need(?:ed)? (?:a|an|some|the|to|good|reliable|help)|need\b|require[sd]?|"
    r"want(?:ed)? to (?:hire|buy|book|get|rent|purchase)|want (?:a|an)|searching for|in search of|"
    r"can (?:anyone|someone|you) (?:suggest|recommend|refer)|please (?:suggest|recommend|refer)|"
    r"(?:suggest|recommend|refer) (?:a|an|me|some|good|any)|anyone know (?:a|an|any|of)|"
    r"planning to (?:hire|buy|book|get|rent|purchase|renovate|redo|do)|interested in (?:buying|booking|hiring|getting)|"
    r"(?:dm|message|contact) me (?:if|with)|seeking)\b", re.I)
_QUOTE = re.compile(
    r"\b(how much|what (?:is|would be|will be) the (?:cost|price|rate|charge)|cost(?:s)? (?:for|of)|price (?:for|of)|"
    r"approximate cost|quotation|quote|estimate|rates? for|charges? for|per sq\.? ?ft|budget)\b", re.I)
_COMPARE = re.compile(
    r"\b(which (?:\w+ ){0,3}(?:is|are) (?:better|best|reliable|good)|which (?:\w+ ){0,3}(?:provider|company|brand|dealer|"
    r"institute|agency|vendor|builder)|better option|\bvs\.?\b|versus|compare|comparison|reviews? (?:of|for|about)|"
    r"experience with|any feedback on|is \w+ (?:good|reliable))", re.I)
_RESEARCH = re.compile(
    r"\b(what should i (?:consider|know|keep in mind)|things to (?:know|consider)|tips|how to|how do i|thinking about|"
    r"considering|exploring|is it worth|pros and cons|what are the|guide to)\b", re.I)
_COST_QUESTION = re.compile(
    r"\b(how much|what (?:is|would be|will be) the (?:approximate |approx |rough )?(?:cost|price|rate)|approximate cost|"
    r"rough (?:cost|estimate)|cost per sq)", re.I)
_PROMO = re.compile(
    r"\b(we offer|we provide|we specialise|we specialize|our services|call us|whatsapp us|dm us|book now|"
    r"limited offer|discount|% off|visit our|our studio|our showroom|our team)\b", re.I)

_BUDGET = re.compile(
    r"((?:budget|spend|afford)[^.!?\n]{0,25}?)?((?:₹|rs\.?|inr)\s?\d[\d,]*(?:\.\d+)?\s?(?:k|lakh|lakhs|lac|lacs|l|cr|crore|crores)?\b|"
    r"\b\d+(?:\.\d+)?\s?(?:k|lakh|lakhs|lac|lacs|cr|crore|crores)\b)", re.I)
_BUDGET_CONTEXT = re.compile(r"\b(budget|spend|afford|within|under|around|upto|up to|max|maximum)\b", re.I)

_TIMELINE = re.compile(
    r"\b(asap|urgent(?:ly)?|immediately|right away|this week|next week|this weekend|tomorrow|this month|next month|"
    r"end of (?:this |the )?month|within (?:a |the next )?(?:\d+|one|two|three|four|six|few) (?:days?|weeks?|months?)|"
    r"in (?:the next )?(?:\d+|one|two|three|four|six|few) (?:days?|weeks?|months?)|"
    r"by (?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?|diwali|ganesh chaturthi|new year|year end)|before (?:diwali|ganesh chaturthi|"
    r"the monsoon|monsoon|new year|possession|handover)|next year|this year|"
    r"(?:in|this|next) (?:jan(?:uary)?|feb(?:ruary)?|march|april|may|june|july|august|september|october|november|december))\b",
    re.I)
_NEAR_TERM = re.compile(
    r"asap|urgent|immediately|right away|this week|next week|weekend|tomorrow|this month|next month|end of|"
    r"within (?:a |the next )?(?:\d|one|two|three|four|few) (?:days?|weeks?)|in (?:the next )?(?:\d|one|two|few) (?:days?|weeks?)|"
    r"within (?:a |the next )?(?:1|one) month|before diwali|by diwali", re.I)

_SPEC_PATTERNS = [
    (re.compile(r"\b\d\s?bhk\b", re.I), "size"),
    (re.compile(r"\b\d[\d,]*\s?(?:sq\.? ?ft|sqft|square feet|sq\.? ?m)\b", re.I), "area"),
    (re.compile(r"\b(modular kitchen|wardrobes?|false ceiling|full home|complete home|living room|bedroom|kitchen|"
                r"bathroom|painting|flooring|lighting|furniture|turnkey|office interiors?|villa|row house|penthouse)\b", re.I), "scope"),
    (re.compile(r"\b(new flat|new home|resale|ready possession|under construction|bare shell|possession)\b", re.I), "stage"),
    (re.compile(r"\b(suv|sedan|hatchback|ev|electric|diesel|petrol|automatic|cng)\b", re.I), "vehicle_spec"),
    (re.compile(r"\b(jee|neet|cat|upsc|mpsc|gre|ielts|class \d+|grade \d+|12th|10th)\b", re.I), "course_spec"),
    (re.compile(r"\b(\d+\s?(?:days?|nights?)|family of \d|\d+ people|group of \d+|honeymoon)\b", re.I), "trip_spec"),
    (re.compile(r"\b(\d[\d,]*\s?(?:units|pcs|pieces|kg|tonnes?|litres?|nos))\b", re.I), "quantity"),
]


def _span(m: re.Match | None) -> str | None:
    return m.group(0).strip() if m else None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


_STOP = {"a", "an", "the", "for", "in", "of", "to", "my", "our", "and", "or", "with", "on", "at", "near", "i", "me", "is",
         "good", "best", "need", "looking", "want", "planning", "require", "searching"}


def phrase_matches(phrase: str, text_norm: str) -> bool:
    """A phrase matches when it occurs verbatim, or all its significant tokens
    occur in the content (tolerant of word order and filler words)."""
    p = _norm(phrase)
    if not p:
        return False
    if f" {p} " in f" {text_norm} ":
        return True
    toks = [t for t in p.split() if t not in _STOP]
    if not toks:
        return False
    words = set(text_norm.split())

    def has(t: str) -> bool:
        return t in words or (t.endswith("s") and t[:-1] in words) or (t + "s") in words

    return all(has(t) for t in toks)


def match_keywords(text: str, include: list[str], negative: list[str]) -> tuple[list[str], list[str]]:
    tn = _norm(text)
    inc = [k for k in include if phrase_matches(k, tn)]
    neg = [k for k in negative if f" {_norm(k)} " in f" {tn} " or phrase_matches(k, tn) and len(_norm(k).split()) > 1]
    return inc, neg


def best_offering(text: str, offerings: list[str], matched: list[str]) -> str | None:
    tn = _norm(text)
    best, best_score = None, 0
    for off in offerings:
        toks = [t for t in _norm(off).split() if t not in _STOP]
        score = sum(1 for t in toks if t in tn)
        if score > best_score:
            best, best_score = off, score
    if best:
        return best
    return matched[0] if matched else None


def classify_and_extract(text: str, signal_type: str = "post", offerings: list[str] | None = None,
                         matched_keywords: list[str] | None = None) -> dict:
    offerings = offerings or []
    matched_keywords = matched_keywords or []
    m_exp = _EXPLICIT.search(text)
    m_quote = _QUOTE.search(text)
    m_cmp = _COMPARE.search(text)
    m_res = _RESEARCH.search(text)
    m_promo = _PROMO.search(text)

    # Budget: explicit amount, only when phrased as a budget/price constraint
    budget, budget_ev = None, None
    for bm in _BUDGET.finditer(text):
        window = text[max(0, bm.start() - 30): bm.end() + 5]
        if bm.group(1) or _BUDGET_CONTEXT.search(window) or re.match(r"\s*(?:₹|rs|inr)", bm.group(2), re.I):
            budget = bm.group(2).strip()
            budget_ev = text[max(0, bm.start() - 30): bm.end()].strip()
            break
    m_time = _TIMELINE.search(text)
    timeline = _span(m_time)
    near_term = bool(timeline and _NEAR_TERM.search(timeline))

    specs = []
    for rx, kind in _SPEC_PATTERNS:
        for sm in rx.finditer(text):
            v = sm.group(0).strip()
            if v.lower() not in {s["value"].lower() for s in specs}:
                specs.append({"kind": kind, "value": v})

    signals = []
    if m_exp:
        signals.append({"signal": "explicit_need", "evidence": _span(m_exp)})
    if timeline:
        signals.append({"signal": "timeline", "evidence": timeline})
    if m_quote:
        signals.append({"signal": "quote_or_budget", "evidence": _span(m_quote)})
    if m_cmp:
        signals.append({"signal": "comparison", "evidence": _span(m_cmp)})
    if m_res:
        signals.append({"signal": "research", "evidence": _span(m_res)})

    promotional = bool(m_promo) and not m_exp
    if signal_type in ("engagement", "comment") and not m_exp and not m_quote:
        category, conf = "weak", "high"
    elif _COST_QUESTION.search(text) and not (m_exp and timeline and _NEAR_TERM.search(timeline or "")):
        category, conf = "quote", "high"
    elif m_exp and timeline:
        category, conf = "time_bound", "high"
    elif m_exp:
        category, conf = "explicit", "high" if matched_keywords else "medium"
    elif m_quote and ("?" in text or re.search(r"\b(quote|quotation|estimate)\b", text, re.I)):
        category, conf = "quote", "high"
    elif m_cmp:
        category, conf = "comparison", "medium"
    elif m_res:
        category, conf = "research", "medium"
    elif m_quote:
        category, conf = "quote", "medium"
    else:
        category, conf = "weak", "low"

    product = best_offering(text, offerings, matched_keywords)
    extraction = {
        "intent": {"value": category, "label": INTENT_CATEGORIES[category], "confidence": conf,
                   "evidence": (signals[0]["evidence"] if signals else None)},
        "product_service": {"value": product, "confidence": "high" if product and matched_keywords else ("medium" if product else "low"),
                            "evidence": ", ".join(matched_keywords[:3]) or None},
        "budget": {"value": budget, "confidence": "high" if budget else None, "evidence": budget_ev,
                   "note": None if budget else "Not explicitly stated - left null"},
        "timeline": {"value": timeline, "near_term": near_term, "confidence": "high" if timeline else None,
                     "evidence": timeline, "note": None if timeline else "Not explicitly stated - left null"},
        "requirement_details": {"value": [s["value"] for s in specs], "confidence": "high" if specs else None},
    }
    return {
        "intent_category": category,
        "intent_confidence": conf,
        "intent_signals": signals,
        "promotional": promotional,
        "product_service": product,
        "requirement_details": specs,
        "budget": budget,
        "timeline": timeline,
        "near_term": near_term,
        "extraction": extraction,
    }


def summarise(ex: dict, loc: dict) -> str:
    """Machine-generated requirement summary - always labelled as such in UI/export."""
    parts = [INTENT_CATEGORIES[ex["intent_category"]]]
    if ex["product_service"]:
        parts.append(f"for {ex['product_service']}")
    details = [s["value"] for s in ex["requirement_details"]][:3]
    if details:
        parts.append(f"({', '.join(details)})")
    s = " ".join(parts)
    if loc.get("locality") or loc.get("city"):
        place = ", ".join(x for x in [loc.get("locality"), loc.get("city")] if x)
        s += f"; location {place} ({loc['location_type'].replace('_', ' ')})"
    if ex["budget"]:
        s += f"; stated budget {ex['budget']}"
    if ex["timeline"]:
        s += f"; stated timeline '{ex['timeline']}'"
    return s + "."
