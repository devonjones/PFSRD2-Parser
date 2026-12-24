"""The parts of a stat block that spells and rituals print the same way."""

import re

from bs4 import BeautifulSoup

from universal.utils import get_text, trim_breaks

_HEIGHTENED_RE = re.compile(r"^Heightened\b")
_AMP_HEIGHTENED_RE = re.compile(r"^Amp Heightened\b")
# Minor words that stay lowercase mid-title (AoN page titles capitalize
# them inconsistently: "Arms Of Nature" vs "Arms of Nature", "Show The Way").
_TITLE_MINOR_WORDS = {
    "a",
    "an",
    "and",
    "at",
    "but",
    "by",
    "for",
    "from",
    "in",
    "nor",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}
_DISTANCE_PATTERN = re.compile(r"^([\d,]+)\s*(feet|foot|ft|miles?|Feet)(?:\s|$)", re.I)
_AREA_PATTERN_SPELL = re.compile(
    r"(\d+)[- ](foot|mile)(?:[- ]radius)?\s*(line|cone|burst|emanation|wall|cylinder)",
    re.I,
)
_AREA_CYLINDER = re.compile(
    r"(\d+)[- ]foot[- ]radius,?\s*(\d+)[- ]foot[- ]tall\s*cylinder",
    re.I,
)
_SHAPE_MAP_SPELL = {
    "line": "line",
    "cone": "cone",
    "burst": "burst",
    "emanation": "emanation",
    "wall": "wall",
    "cylinder": "cylinder",
}


def split_on_hr(bs, before=True):
    """Find the next <hr> in bs and extract content from one side.

    If before=True, extracts siblings before the hr (stats section).
    If before=False, extracts siblings after the hr (heightened section).
    Returns the extracted text, or None if no <hr> found.
    The <hr> is decomposed in either case.
    """
    hr = bs.find("hr")
    if not hr:
        return None
    if before:
        parts = []
        for sibling in list(hr.previous_siblings):
            parts.insert(0, str(sibling))
            sibling.extract()
    else:
        parts = []
        for sibling in list(hr.next_siblings):
            parts.append(str(sibling))
            sibling.extract()
    hr.decompose()
    return "".join(parts).strip()


def normalize_title_case(name):
    """Lowercase minor words except in first/last position.

    Only ever LOWERCASES already-capitalized minor words — it never
    capitalizes anything, so intentional lowercase styling survives.
    """
    words = name.split(" ")
    for i, w in enumerate(words):
        if i == 0 or i == len(words) - 1:
            continue
        # A word after punctuation starts a new phrase and keeps its case
        # ("For Love, For Lightning").
        if words[i - 1].endswith((",", ":", ";", "—", "-")):
            continue
        if w.lower() in _TITLE_MINOR_WORDS and w[:1].isupper():
            words[i] = w.lower()
    return " ".join(words)


def extract_heightened(spell, text):
    """Extract heightened entries into a structured array."""
    bs = BeautifulSoup(text, "html.parser")
    heightened = []
    for bold in bs.find_all("b"):
        label = get_text(bold).strip()
        if not (_HEIGHTENED_RE.match(label) or _AMP_HEIGHTENED_RE.match(label)):
            continue
        # Parse the level/increment from the label
        entry = parse_heightened_label(label)
        # Collect text until next <b> that's a heightened label
        parts = []
        node = bold.next_sibling
        while node:
            if getattr(node, "name", None) == "b":
                next_label = get_text(node).strip()
                if _HEIGHTENED_RE.match(next_label) or _AMP_HEIGHTENED_RE.match(next_label):
                    break
            parts.append(str(node))
            node = node.next_sibling
        entry["text"] = trim_breaks("".join(parts))
        heightened.append(entry)
    if heightened:
        spell["heightened"] = heightened


def parse_heightened_label(label):
    """Parse 'Heightened (+1)', 'Heightened (4th)', 'Amp Heightened (+2)' etc."""
    entry = {
        "type": "stat_block_section",
        "subtype": "heightened",
    }
    if label.startswith("Amp"):
        entry["amp"] = True
    # Extract the parenthetical
    match = re.search(r"\(([^)]+)\)", label)
    assert match, f"Heightened label without parenthetical: {label!r}"
    inner = match.group(1).strip()
    if inner.startswith("+"):
        entry["increment"] = int(inner[1:])
    else:
        # "4th", "9th", "10th" -> extract number
        level_match = re.match(r"(\d+)", inner)
        assert level_match, f"Can't parse heightened level: {inner!r}"
        entry["level"] = int(level_match.group(1))
    return entry


def parse_range(text):
    """Parse a spell range string into a structured range object."""
    text = text.strip()
    result = {
        "type": "stat_block_section",
        "subtype": "range",
        "text": text,
    }

    lower = text.lower()

    # Touch
    if lower == "touch":
        result["range"] = 0
        result["unit"] = "feet"
        result["touch"] = True
        return result

    # "touch or X feet"
    if lower.startswith("touch or "):
        result["touch"] = True
        # Try to extract the numeric part
        remainder = text[len("touch or ") :]
        parsed = parse_distance(remainder)
        if parsed:
            result["range"] = parsed[0]
            result["unit"] = parsed[1]
        return result

    # Standard numeric: "X feet", "X miles"
    parsed = parse_distance(text)
    if parsed:
        result["range"] = parsed[0]
        result["unit"] = parsed[1]
        return result

    # Area-like values in range field: "30-foot cone", "20-foot emanation"
    area = parse_single_area(text)
    if area:
        # These are areas misplaced in range — keep as range object but
        # store the area size as the range. The text preserves what AoN said.
        result["range"] = area["size"]
        result["unit"] = area["unit"]
        return result

    # Unparseable ("varies", "planetary", "unlimited", "see text", etc.)
    # Keep just the text
    return result


def parse_area(text):
    """Parse a spell area string into a structured area object or list."""
    text = text.strip()

    # Try as a single area first
    area = parse_single_area(text)
    if area:
        return area

    # Compound: "10-foot-radius burst, 30-foot cone, or 60-foot line"
    # Split on ", or " and ", " and try each part
    parts = re.split(r",\s*(?:or\s+)?|\s+or\s+", text)
    areas = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        area = parse_single_area(part)
        if area:
            areas.append(area)

    if areas:
        # For compound areas, return the first parsed area but keep full text
        result = areas[0]
        result["text"] = text
        return result

    # Unparseable — return as text-only object
    return {
        "type": "stat_block_section",
        "subtype": "area",
        "text": text,
    }


def parse_distance(text):
    """Parse 'X feet' or 'X miles' from text. Returns (value, unit) or None."""
    text = text.strip()
    # Strip trailing parenthetical modifiers
    if "(" in text:
        text = text[: text.index("(")].strip()
    m = _DISTANCE_PATTERN.match(text)
    if m:
        value = int(m.group(1).replace(",", ""))
        raw_unit = m.group(2).lower()
        unit = "miles" if raw_unit.startswith("mile") else "feet"
        return (value, unit)
    return None


def parse_single_area(text):
    """Parse a single area string like '30-foot cone'. Returns area object or None."""
    text = text.strip()

    # Cylinder: "10-foot radius, 50-foot-tall cylinder"
    m = _AREA_CYLINDER.search(text)
    if m:
        return {
            "type": "stat_block_section",
            "subtype": "area",
            "text": text,
            "shape": "cylinder",
            "size": int(m.group(1)),
            "unit": "feet",
        }

    # Standard shapes: "30-foot cone", "10-foot burst", "10-foot-radius emanation"
    m = _AREA_PATTERN_SPELL.search(text)
    if m:
        size = int(m.group(1))
        raw_unit = m.group(2).lower()
        shape = _SHAPE_MAP_SPELL[m.group(3).lower()]
        unit = "miles" if raw_unit == "mile" else "feet"
        return {
            "type": "stat_block_section",
            "subtype": "area",
            "text": text,
            "shape": shape,
            "size": size,
            "unit": unit,
        }

    return None
