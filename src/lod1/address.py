"""Address normalisation so that HDB "BISHAN ST 13" and OSM "Bishan Street 13" compare equal.

HDB Property Information abbreviates street-type words; OSM spells them out (mostly). Both sides go through the
same function, so the join key is symmetric.
"""

import re

# HDB street-name abbreviations (token -> full word). Only whole tokens are expanded.
ABBREVIATIONS = {
    "AVE": "AVENUE",
    "BT": "BUKIT",
    "CL": "CLOSE",
    "CRES": "CRESCENT",
    "CTR": "CENTRE",
    "CTRL": "CENTRAL",
    "CWEALTH": "COMMONWEALTH",
    "DR": "DRIVE",
    "GDNS": "GARDENS",
    "HTS": "HEIGHTS",
    "JLN": "JALAN",
    "KG": "KAMPONG",
    "LOR": "LORONG",
    "MKT": "MARKET",
    "NTH": "NORTH",
    "PK": "PARK",
    "PL": "PLACE",
    "RD": "ROAD",
    "SQ": "SQUARE",
    "ST": "STREET",
    "STH": "SOUTH",
    "TER": "TERRACE",
    "TG": "TANJONG",
    "UPP": "UPPER",
}


def normalise_street(name: str | None) -> str | None:
    """Upper-case, drop punctuation, expand abbreviations. "ST" as the first word means SAINT, not STREET."""
    if not name:
        return None
    s = name.upper().replace("'", "").replace(".", " ").replace(",", " ")
    tokens = [t for t in re.split(r"[\s\-]+", s) if t]
    out = []
    for i, t in enumerate(tokens):
        if t == "ST" and i == 0 and len(tokens) > 1:
            out.append("SAINT")
        else:
            out.append(ABBREVIATIONS.get(t, t))
    return " ".join(out) or None


def normalise_block(value: str | None) -> str | None:
    """'Blk 08a' -> '8A'. Returns None for empty values."""
    if value is None:
        return None
    s = re.sub(r"^(BLK|BLOCK)\s*", "", str(value).strip().upper())
    s = re.sub(r"\s+", "", s)
    m = re.fullmatch(r"0*(\d+)([A-Z]?)", s)
    if m:
        return m.group(1) + m.group(2)
    return s or None


def osm_address_keys(tags: dict) -> list[tuple[str, str]]:
    """All (block, street) keys an OSM element claims. 'addr:housenumber=1;3' yields two keys."""
    street = normalise_street(tags.get("addr:street"))
    hn = tags.get("addr:housenumber")
    if not street or not hn:
        return []
    keys = []
    for part in re.split(r"[;,]", hn):
        blk = normalise_block(part)
        if blk:
            keys.append((blk, street))
    return keys


def hdb_key(row: dict) -> tuple[str, str]:
    return normalise_block(row["blk_no"]), normalise_street(row["street"])
