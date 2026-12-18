"""Pilot postal / locality reference dataset.

IMPORTANT: this is a small *pilot* reference set covering the pilot geography
(Pune, plus a few Mumbai entries used to exercise ambiguous-name handling).
Centroids are approximate locality centroids. Before production it must be
replaced by an approved, licensed postal dataset (e.g. India Post PIN
directory) and a licensed geocoding provider (BRD section 15 / 18).
"""
from __future__ import annotations

DATASET_VERSION = "pilot-postal-ref-2026.12"
DATASET_NAME = "Pilot postal reference dataset (Pune pilot)"

CITIES = [
    {"city": "Pune", "state": "Maharashtra", "country": "India", "lat": 18.5204, "lng": 73.8567,
     "aliases": ["pune", "poona", "pcmc", "pimpri-chinchwad", "pimpri chinchwad"]},
    {"city": "Mumbai", "state": "Maharashtra", "country": "India", "lat": 19.0760, "lng": 72.8777,
     "aliases": ["mumbai", "bombay"]},
]

# locality, city, pin, lat, lng, aliases
LOCALITIES = [
    ("Wakad", "Pune", "411057", 18.5989, 73.7650, ["wakad"]),
    ("Hinjewadi", "Pune", "411057", 18.5913, 73.7389, ["hinjewadi", "hinjawadi", "hinjewadi phase 1", "hinjewadi phase 2"]),
    ("Baner", "Pune", "411045", 18.5590, 73.7868, ["baner"]),
    ("Balewadi", "Pune", "411045", 18.5770, 73.7795, ["balewadi", "balewadi high street"]),
    ("Aundh", "Pune", "411007", 18.5580, 73.8075, ["aundh"]),
    ("Pashan", "Pune", "411021", 18.5362, 73.7940, ["pashan"]),
    ("Bavdhan", "Pune", "411021", 18.5100, 73.7800, ["bavdhan"]),
    ("Kothrud", "Pune", "411038", 18.5074, 73.8077, ["kothrud"]),
    ("Warje", "Pune", "411058", 18.4844, 73.8000, ["warje"]),
    ("Deccan Gymkhana", "Pune", "411004", 18.5167, 73.8410, ["deccan", "deccan gymkhana"]),
    ("Shivajinagar", "Pune", "411005", 18.5308, 73.8475, ["shivajinagar", "shivaji nagar"]),
    ("Koregaon Park", "Pune", "411001", 18.5362, 73.8940, ["koregaon park"]),
    ("Kalyani Nagar", "Pune", "411006", 18.5463, 73.9033, ["kalyani nagar", "kalyaninagar"]),
    ("Yerawada", "Pune", "411006", 18.5523, 73.8860, ["yerawada", "yerwada"]),
    ("Viman Nagar", "Pune", "411014", 18.5679, 73.9143, ["viman nagar", "vimannagar"]),
    ("Kharadi", "Pune", "411014", 18.5515, 73.9348, ["kharadi"]),
    ("Wagholi", "Pune", "412207", 18.5808, 73.9787, ["wagholi"]),
    ("Hadapsar", "Pune", "411028", 18.5089, 73.9260, ["hadapsar"]),
    ("Magarpatta", "Pune", "411013", 18.5150, 73.9270, ["magarpatta", "magarpatta city"]),
    ("Kondhwa", "Pune", "411048", 18.4776, 73.8907, ["kondhwa"]),
    ("Undri", "Pune", "411060", 18.4530, 73.9010, ["undri"]),
    ("Katraj", "Pune", "411046", 18.4575, 73.8677, ["katraj"]),
    ("Pimple Saudagar", "Pune", "411027", 18.5970, 73.8000, ["pimple saudagar"]),
    ("Pimpri", "Pune", "411018", 18.6298, 73.7997, ["pimpri"]),
    ("Chinchwad", "Pune", "411033", 18.6446, 73.7926, ["chinchwad"]),
    ("Ravet", "Pune", "412101", 18.6492, 73.7414, ["ravet"]),
    # Mumbai entries (also exercise ambiguous-name resolution: "Shivaji Nagar")
    ("Shivaji Nagar (Govandi)", "Mumbai", "400043", 19.0580, 72.9200, ["shivaji nagar", "shivajinagar"]),
    ("Andheri West", "Mumbai", "400058", 19.1364, 72.8296, ["andheri west", "andheri"]),
    ("Powai", "Mumbai", "400076", 19.1176, 72.9060, ["powai"]),
]


def localities() -> list[dict]:
    out = []
    for name, city, pin, lat, lng, aliases in LOCALITIES:
        c = next(x for x in CITIES if x["city"] == city)
        out.append({"locality": name, "city": city, "state": c["state"], "country": c["country"],
                    "pin": pin, "lat": lat, "lng": lng, "aliases": aliases})
    return out


LOCALITY_INDEX = localities()
PIN_INDEX: dict[str, list[dict]] = {}
for _l in LOCALITY_INDEX:
    PIN_INDEX.setdefault(_l["pin"], []).append(_l)


def validate_pin(pin: str) -> dict:
    """Validate a PIN against the approved reference dataset. Never guesses."""
    pin = (pin or "").strip()
    if not (len(pin) == 6 and pin.isdigit() and pin[0] != "0"):
        return {"pin": pin, "valid_format": False, "validated": False, "localities": [],
                "provenance": "Invalid PIN format"}
    matches = PIN_INDEX.get(pin, [])
    return {
        "pin": pin,
        "valid_format": True,
        "validated": bool(matches),
        "localities": [{"locality": m["locality"], "city": m["city"], "state": m["state"],
                        "lat": m["lat"], "lng": m["lng"]} for m in matches],
        "provenance": f"{DATASET_NAME} v{DATASET_VERSION}" if matches else
        f"Not found in {DATASET_NAME} v{DATASET_VERSION} - status unverified",
    }


def find_locality(name: str, city: str | None = None) -> list[dict]:
    n = name.strip().lower()
    res = [l for l in LOCALITY_INDEX if n == l["locality"].lower() or n in l["aliases"]]
    if city:
        res = [l for l in res if l["city"].lower() == city.lower()]
    return res


def hierarchy() -> list[dict]:
    """Country > state > city > locality hierarchy for filter UIs."""
    out: dict = {}
    for l in LOCALITY_INDEX:
        country = out.setdefault(l["country"], {})
        state = country.setdefault(l["state"], {})
        state.setdefault(l["city"], []).append({"locality": l["locality"], "pin": l["pin"], "lat": l["lat"], "lng": l["lng"]})
    return [
        {"country": c, "states": [
            {"state": s, "cities": [{"city": ci, "localities": sorted(locs, key=lambda x: x["locality"])}
                                    for ci, locs in cities.items()]}
            for s, cities in states.items()]}
        for c, states in out.items()
    ]
