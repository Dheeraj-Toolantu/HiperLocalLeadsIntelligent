"""Hyperlocal location intelligence (BRD section 10).

* Extracts place names and PIN codes from content.
* Classifies each location as service/purchase area, business location,
  author-stated location, mentioned location or unknown/ambiguous.
* Validates PIN codes only against the approved reference dataset; a PIN is
  never derived from a locality and never guessed.
* Keeps records unlocated/ambiguous rather than guessing.
"""
from __future__ import annotations

import math
import re

from ..reference import postal

LOCATION_TYPES = ["service", "business", "author_stated", "mentioned", "unknown"]
LOCATION_TYPE_LABELS = {
    "service": "Service / purchase area",
    "business": "Business location",
    "author_stated": "Author-stated location",
    "mentioned": "Mentioned location",
    "unknown": "Unknown / ambiguous",
}

_NEED = re.compile(
    r"\b(looking for|look for|need|needs|needed|require|required|want|wanted|hire|hiring a|recommend|suggest|"
    r"searching for|in search of|anyone know|planning|quote|quotation|interested in|enquir|how much|cost|price|"
    r"which|best|reliable|comparing|options|better)", re.I)
_AUTHOR = re.compile(
    r"\b(i live|i stay|i'm staying|i am staying|i am from|i'm from|im from|i reside|living in|staying in|"
    r"resident of|i am based|i'm based|we live|we stay|currently in|my home is in|i'm in|i am in)\b[^.!?\n]{0,25}$", re.I)
_BUSINESS = re.compile(
    r"\b((our|my)\s+(new\s+)?(studio|shop|office|showroom|store|company|firm|outlet|workshop|clinic|institute|"
    r"agency|dealership|branch|factory)|we are (based|located)|located (in|at)|visit us (in|at))\b[^.!?\n]{0,25}$", re.I)
_PROPERTY = re.compile(
    r"\b(flat|home|house|apartment|apt|property|villa|plot|bungalow|row house|office space|shop|2bhk|3bhk|1bhk|"
    r"4bhk|bhk|society|site|premises|land)\b[^.!?\n]{0,20}\b(in|at|near|around)\s*$", re.I)
_SERVICE_PREP = re.compile(r"\b(in|at|near|around|within|for)\s*$", re.I)
_PIN = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _alias_table():
    rows = []
    for loc in postal.LOCALITY_INDEX:
        for a in set(loc["aliases"] + [loc["locality"].lower()]):
            rows.append((a, "locality"))
    for c in postal.CITIES:
        for a in c["aliases"]:
            rows.append((a, "city"))
    rows = sorted(set(rows), key=lambda r: -len(r[0]))
    return rows


_ALIASES = _alias_table()
_ALIAS_RE = re.compile(r"\b(" + "|".join(re.escape(a) for a, _ in _ALIASES) + r")\b", re.I)
_ALIAS_KIND = {a: k for a, k in _ALIASES}


def _sentence_bounds(text: str, pos: int) -> tuple[int, int]:
    start = max(text.rfind(".", 0, pos), text.rfind("!", 0, pos), text.rfind("?", 0, pos), text.rfind("\n", 0, pos)) + 1
    ends = [i for i in (text.find(".", pos), text.find("!", pos), text.find("?", pos), text.find("\n", pos)) if i != -1]
    return start, (min(ends) if ends else len(text))


def _classify(text: str, start: int, end: int) -> tuple[str, str]:
    """Return (location_type, confidence) for a mention at text[start:end]."""
    before = text[max(0, start - 70):start]
    s0, s1 = _sentence_bounds(text, start)
    sentence = text[s0:s1]
    if _AUTHOR.search(before):
        return "author_stated", "high"
    if _BUSINESS.search(before):
        return "business", "high"
    need_in_sentence = bool(_NEED.search(sentence))
    need_in_post = bool(_NEED.search(text))
    if _PROPERTY.search(before):
        # e.g. "interior designer for my flat in Baner" (high) or
        # "I purchased a flat in Wakad. Looking for a designer." (likely - medium)
        return "service", "high" if need_in_sentence else ("medium" if need_in_post else "low")
    if need_in_sentence and _SERVICE_PREP.search(before):
        return "service", "high"
    if need_in_sentence and re.match(r"\s*(area|side|region|location)\b", text[end:end + 12], re.I):
        return "service", "high"
    return "mentioned", "medium"


def extract_locations(text: str) -> dict:
    mentions = []
    cities_mentioned: set[str] = set()
    for m in _ALIAS_RE.finditer(text):
        alias = m.group(1).lower()
        kind = _ALIAS_KIND.get(alias)
        if kind == "city":
            city = next(c["city"] for c in postal.CITIES if alias in c["aliases"])
            cities_mentioned.add(city)
            ltype, conf = _classify(text, m.start(), m.end())
            mentions.append({"kind": "city", "text": m.group(0), "city": city, "start": m.start(), "end": m.end(),
                             "type": ltype, "confidence": conf})
        else:
            cands = [l for l in postal.LOCALITY_INDEX if alias in l["aliases"] or alias == l["locality"].lower()]
            ltype, conf = _classify(text, m.start(), m.end())
            mentions.append({"kind": "locality", "text": m.group(0), "candidates": cands, "start": m.start(),
                             "end": m.end(), "type": ltype, "confidence": conf})

    pins = []
    for m in _PIN.finditer(text):
        v = postal.validate_pin(m.group(1))
        ltype, conf = _classify(text, m.start(), m.end())
        pins.append({"pin": m.group(1), "validation": v, "start": m.start(), "type": ltype, "confidence": conf})

    result = {
        "country": None, "state": None, "city": None, "locality": None,
        "location_type": "unknown", "location_confidence": "low", "location_evidence": None,
        "location_provenance": "No place name found in the evidence; left unlocated rather than guessed.",
        "other_locations": [], "pin": None, "pin_status": "unknown", "pin_raw": None,
        "pin_provenance": "No PIN code stated in the evidence; PIN is never inferred from a locality.",
        "lat": None, "lng": None, "coords_reliable": False, "review_reasons": [],
    }

    # Resolve locality mentions against city context
    resolved = []
    for mt in [x for x in mentions if x["kind"] == "locality"]:
        cands = mt["candidates"]
        if cities_mentioned:
            narrowed = [c for c in cands if c["city"] in cities_mentioned]
            if narrowed:
                cands = narrowed
        mt["resolved"] = cands[0] if len(cands) == 1 else None
        mt["ambiguous"] = len(cands) > 1
        mt["cands"] = cands
        resolved.append(mt)

    priority = {"service": 0, "author_stated": 2, "business": 3, "mentioned": 1}
    loc_mentions = sorted(resolved, key=lambda x: (priority.get(x["type"], 9), x["start"]))
    city_mentions = [x for x in mentions if x["kind"] == "city"]

    for mt in resolved:
        label = mt["resolved"]["locality"] + ", " + mt["resolved"]["city"] if mt["resolved"] else mt["text"]
        result["other_locations"].append({"text": mt["text"], "resolved": label, "type": mt["type"],
                                          "type_label": LOCATION_TYPE_LABELS[mt["type"]],
                                          "ambiguous": mt["ambiguous"]})

    primary = loc_mentions[0] if loc_mentions else None
    dataset = f"{postal.DATASET_NAME} v{postal.DATASET_VERSION}"

    if primary is not None:
        service_cities = {m["resolved"]["city"] for m in resolved if m["type"] == "service" and m["resolved"]}
        if primary["ambiguous"]:
            opts = "; ".join(f"{c['locality']} ({c['city']})" for c in primary["cands"])
            result.update(location_type="unknown", location_confidence="low",
                          location_evidence=primary["text"],
                          location_provenance=f"Ambiguous place name '{primary['text']}' matches: {opts}. "
                                              "No disambiguating city in the evidence - kept unassigned.")
            result["review_reasons"].append("Ambiguous location")
        elif len(service_cities) > 1:
            result.update(location_type="unknown", location_confidence="low", location_evidence=primary["text"],
                          location_provenance="Conflicting service locations in different cities - kept unassigned.")
            result["review_reasons"].append("Conflicting locations")
        else:
            loc = primary["resolved"]
            conf = primary["confidence"]
            if primary["type"] == "mentioned":
                conf = "low"
            s0, s1 = _sentence_bounds(text, primary["start"])
            result.update(
                country=loc["country"], state=loc["state"], city=loc["city"], locality=loc["locality"],
                location_type=primary["type"], location_confidence=conf,
                location_evidence=text[s0:s1].strip(),
                lat=loc["lat"], lng=loc["lng"], coords_reliable=True,
                location_provenance=(
                    f"Extracted from text '{primary['text']}'"
                    + (f" with city context '{', '.join(sorted(cities_mentioned))}'" if cities_mentioned else "")
                    + f"; classified as {LOCATION_TYPE_LABELS[primary['type']].lower()} from surrounding wording; "
                    f"normalised against {dataset}. Locality centroid used for radius filtering."
                ),
            )
            if primary["type"] == "author_stated":
                result["location_provenance"] += " This is where the author says they are, not necessarily where the service is needed."
    elif city_mentions:
        cm = sorted(city_mentions, key=lambda x: (priority.get(x["type"], 9), x["start"]))[0]
        c = next(x for x in postal.CITIES if x["city"] == cm["city"])
        s0, s1 = _sentence_bounds(text, cm["start"])
        result.update(
            country=c["country"], state=c["state"], city=c["city"], location_type=cm["type"],
            location_confidence="medium" if cm["type"] == "service" else "low",
            location_evidence=text[s0:s1].strip(), lat=c["lat"], lng=c["lng"], coords_reliable=False,
            location_provenance=f"City-level only ('{cm['text']}'); no locality stated. Normalised against {dataset}. "
                                "Coordinates not precise enough for radius filtering.",
        )

    # PIN validation - independent of locality, never guessed
    if pins:
        p = pins[0]
        v = p["validation"]
        result["pin_raw"] = p["pin"]
        if not v["validated"]:
            result.update(pin_status="unverified", pin=None,
                          pin_provenance=f"PIN {p['pin']} stated in evidence but {v['provenance']}.")
            result["review_reasons"].append("PIN not verifiable")
        else:
            pin_locs = v["localities"]
            if result["locality"]:
                if any(pl["locality"] == result["locality"] for pl in pin_locs):
                    result.update(pin=p["pin"], pin_status="validated",
                                  pin_provenance=f"PIN {p['pin']} stated in evidence and matched to "
                                                 f"{result['locality']} in {dataset}.")
                else:
                    result.update(pin=None, pin_status="conflict",
                                  pin_provenance=f"PIN {p['pin']} is valid ({', '.join(pl['locality'] for pl in pin_locs)}) "
                                                 f"but conflicts with stated locality {result['locality']} - not displayed as validated.")
                    result["review_reasons"].append("PIN conflicts with locality")
            else:
                result.update(pin=p["pin"], pin_status="validated",
                              pin_provenance=f"PIN {p['pin']} stated in evidence and found in {dataset}.")
                if len(pin_locs) == 1:
                    pl = pin_locs[0]
                    result["review_reasons"] = [r for r in result["review_reasons"] if r != "Ambiguous location"]
                    result.update(country="India", state=pl["state"], city=pl["city"], locality=pl["locality"],
                                  lat=pl["lat"], lng=pl["lng"], coords_reliable=True,
                                  location_type=p["type"] if p["type"] != "mentioned" else result["location_type"],
                                  location_confidence="medium",
                                  location_provenance=f"Locality derived from validated PIN {p['pin']} ({dataset}).")
    return result
