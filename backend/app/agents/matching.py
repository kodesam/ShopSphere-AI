"""Product Matching Agent: normalizes brands, model IDs, sizes, variants, currencies and shipping,
then groups offers that are the same product so they can be compared fairly."""

import re
from dataclasses import dataclass, field

from . import fx

KNOWN_BRANDS = {
    "samsung", "lg", "sony", "tcl", "hisense", "apple", "lenovo", "hp", "dell", "asus", "acer", "msi",
    "jbl", "xiaomi", "redmi", "poco", "oneplus", "realme", "oppo", "vivo", "motorola", "nokia", "google",
    "microsoft", "philips", "panasonic", "bose", "canon", "nikon", "huawei", "honor", "nothing", "boat",
    "sennheiser", "anker", "logitech", "whirlpool", "bosch", "godrej", "voltas", "haier",
}
COLORS = {
    "black", "white", "blue", "green", "red", "grey", "gray", "silver", "gold", "pink", "purple", "yellow",
    "orange", "titanium", "graphite", "midnight", "starlight", "olive", "navy", "violet", "beige", "bronze",
}
STOP_WORDS = {"with", "and", "the", "for", "new", "edition", "latest", "pack", "of", "in", "by", "a", "an"}
# Spec-like tokens that contain digits but aren't model IDs.
_SPEC_TOKEN = re.compile(
    r"^(\d+(\.\d+)?(gb|tb|mb|inch|in|cm|mm|hz|w|mah|k|g|mp|ghz|nits|v|a|ram|rom|kg|ml|l)|(lp)?ddr\d|hdr\d*\+?|usb\d*|hdmi\d*|wifi\d*|"
    r"bluetooth\d*|\d+k|\d+g|\d+p|win\d+|windows\d+|ssd\d*)$"
)
_SIZE_RE = re.compile(r"(\d{2,3}(?:\.\d)?)\s*-?\s*(?:inch(?:es)?\b|in\b|[\"”″])", re.I)
_STORAGE_RE = re.compile(r"(\d{1,4})\s?(gb|tb)\b", re.I)
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-+.]*", re.I)

CATALOG_SOURCE = "demo-catalog"


def _tokens(text: str) -> list[str]:
    return [t.lower().strip("-+.") for t in _TOKEN_RE.findall(text.replace("’", "'")) if t.strip("-+.")]


def extract_size(text: str) -> float | None:
    match = _SIZE_RE.search(text)
    return float(match.group(1)) if match else None


def extract_storage(text: str) -> list[str]:
    return sorted({f"{n}{unit.lower()}" for n, unit in _STORAGE_RE.findall(text)}, key=lambda s: (len(s), s))


def extract_color(text: str) -> str | None:
    return next((t for t in _tokens(text) if t in COLORS), None)


def extract_brand(offer: dict) -> str:
    tokens = _tokens(offer["title"])
    for token in tokens:
        if token in KNOWN_BRANDS:
            return token
    declared = (offer.get("brand") or "").lower().strip()
    return declared or (tokens[0] if tokens else "unknown")


def _looks_like_model(token: str) -> bool:
    clean = re.sub(r"[^a-z0-9]", "", token.lower())
    if len(clean) < 3 or not re.search(r"\d", clean) or not re.search(r"[a-z]", clean):
        return False
    return not _SPEC_TOKEN.match(clean)


def extract_model(offer: dict) -> str | None:
    declared = (offer.get("model") or "").strip()
    if declared and " " not in declared and _looks_like_model(declared):
        return re.sub(r"[^A-Z0-9]", "", declared.upper())
    candidates = [re.sub(r"[^A-Z0-9]", "", t.upper()) for t in _tokens(offer["title"]) if _looks_like_model(t)]
    return max(candidates, key=len) if candidates else None


def core_tokens(offer: dict, brand: str) -> frozenset[str]:
    """Words that identify the product itself (not brand, color, storage, size or filler)."""
    skip = {brand, *COLORS, *STOP_WORDS}
    out = set()
    for token in _tokens(re.sub(r"\([^)]*\)", " ", offer["title"])):
        if token in skip or _SPEC_TOKEN.match(re.sub(r"[^a-z0-9]", "", token)) or len(token) < 2:
            continue
        out.add(token)
    return frozenset(out)


@dataclass
class MatchGroup:
    group_id: str
    brand: str
    model: str | None
    key_tokens: frozenset[str]
    offer_ids: list[str] = field(default_factory=list)
    confidences: list[float] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    retailers: set[str] = field(default_factory=set)
    variants: set[str] = field(default_factory=set)


def normalize_offer(offer: dict) -> dict:
    """Adds a `normalized` block: brand, model, size, variant, EUR-equivalent total, shipping certainty."""
    title = offer["title"]
    brand = extract_brand(offer)
    storage = extract_storage(title)
    color = extract_color(title)
    total = float(offer.get("total", offer["price"]))
    shipping_known = offer.get("shipping_known", offer.get("source") == CATALOG_SOURCE)
    total_eur = fx.to_eur(total, offer["currency"])
    variant = " · ".join(part for part in [color, "/".join(storage) or None] if part)
    return {
        **offer,
        "normalized": {
            "brand": brand,
            "model": extract_model(offer),
            "size_inch": extract_size(title),
            "storage": storage,
            "color": color,
            "variant": variant or None,
            "total_eur": total_eur,
            "shipping_known": bool(shipping_known),
            "currency_converted": offer["currency"].upper() != fx.BASE_CURRENCY,
        },
    }


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def group_offers(offers: list[dict], min_similarity: float = 0.6) -> tuple[list[dict], list[MatchGroup]]:
    """Normalizes every offer and assigns it a `match` block pointing at its product group."""
    groups: list[MatchGroup] = []
    by_model: dict[tuple[str, str], MatchGroup] = {}
    enriched: list[dict] = []

    for raw in offers:
        offer = normalize_offer(raw)
        info = offer["normalized"]
        brand, model = info["brand"], info["model"]
        tokens = core_tokens(offer, brand)
        group: MatchGroup | None = None
        confidence = 1.0

        if model:
            group = by_model.get((brand, model))
            if group is None:
                group = MatchGroup(f"{brand}-{model}".lower(), brand, model, tokens)
                by_model[(brand, model)] = group
                groups.append(group)
        else:
            best, best_score = None, 0.0
            for candidate in groups:
                if candidate.brand == brand and candidate.model is None:
                    score = _jaccard(tokens, candidate.key_tokens)
                    if score > best_score:
                        best, best_score = candidate, score
            if best is not None and best_score >= min_similarity:
                group, confidence = best, round(best_score, 2)
            else:
                slug = re.sub(r"[^a-z0-9]+", "-", "-".join(sorted(tokens))[:40]).strip("-") or "item"
                group = MatchGroup(f"{brand}-{slug}", brand, None, tokens)
                groups.append(group)

        group.offer_ids.append(offer["id"])
        group.confidences.append(confidence)
        group.titles.append(offer["title"])
        group.retailers.add(offer["retailer"])
        if info["variant"]:
            group.variants.add(info["variant"])
        offer["match"] = {"group_id": group.group_id, "confidence": confidence}
        enriched.append(offer)

    return enriched, groups


def describe_groups(groups: list[MatchGroup]) -> list[dict]:
    return [
        {
            "group_id": g.group_id,
            "title": min(g.titles, key=len),
            "brand": g.brand,
            "model": g.model,
            "offer_count": len(g.offer_ids),
            "retailers": sorted(g.retailers),
            "variants": sorted(g.variants),
            "confidence": round(sum(g.confidences) / len(g.confidences), 2),
        }
        for g in groups
    ]


def same_product(reference_title: str, offer: dict, reference_brand: str | None = None, reference_model: str | None = None) -> bool:
    """Is `offer` the product described by the reference? Used by the monitor to follow one item.

    A stored brand/model (captured when the user picked the product) beats re-deriving them from the title."""
    ref = {"id": "ref", "title": reference_title, "retailer": "", "currency": "EUR", "price": 1.0}
    ref_brand = (reference_brand or extract_brand(ref)).lower()
    ref_model = reference_model or extract_model(ref)
    cand = normalize_offer(offer)["normalized"]
    if cand["brand"] != ref_brand:
        return False
    if ref_model or cand["model"]:
        return (ref_model or "").upper() == (cand["model"] or "").upper()
    return _jaccard(core_tokens(ref, ref_brand), core_tokens(offer, cand["brand"])) >= 0.6
