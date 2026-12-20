"""Markdown-first recipe parsing and planner contract helpers.

The canonical authoring format is Markdown with optional YAML frontmatter.  Legacy
Markdown is parsed on read, so importing old files does not require a JSON file or
an destructive database migration.
"""

from __future__ import annotations

import math
import re
from typing import Any

import yaml

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
NUMBER_PATTERN = r"\d+\s*/\s*\d+|\d+(?:[.,]\d+)?"
UNIT_ALIASES = {
    "g": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "ml": "ml",
    "l": "l",
    "litr": "l",
    "litry": "l",
    "łyżka": "łyżka",
    "łyżki": "łyżka",
    "łyżeczka": "łyżeczka",
    "łyżeczki": "łyżeczka",
    "ząbek": "ząbek",
    "ząbki": "ząbek",
    "szt": "szt",
    "sztuka": "szt",
    "sztuki": "szt",
    "garść": "garść",
    "garście": "garść",
    "szczypta": "szczypta",
    "kawałek": "kawałek",
    "kawałki": "kawałek",
    "liść": "liść",
    "liście": "liść",
    "ziarno": "ziarno",
    "ziarna": "ziarno",
    "szklanka": "szklanka",
    "szklanki": "szklanka",
    "puszka": "puszka",
    "puszki": "puszka",
    "opakowanie": "opakowanie",
    "paczka": "paczka",
    "paczek": "paczka",
    "pęczek": "pęczek",
    "pęczki": "pęczek",
    "patyczek": "patyczek",
    "patyczki": "patyczek",
    "patyczków": "patyczek",
}
UNIT_PATTERN = "|".join(
    re.escape(unit) for unit in sorted(UNIT_ALIASES, key=len, reverse=True)
)
INGREDIENT_RE = re.compile(
    rf"^(?P<number>{NUMBER_PATTERN})(?:\s+(?P<unit>{UNIT_PATTERN})\b)?\s*(?P<rest>.+)$",
    re.IGNORECASE,
)
RANGE_RE = re.compile(
    rf"^(?P<min>{NUMBER_PATTERN})\s*[-–]\s*(?P<max>{NUMBER_PATTERN})"
    rf"(?:\s+(?P<unit>{UNIT_PATTERN})\b)?\s*(?P<rest>.+)$",
    re.IGNORECASE,
)
APPROXIMATE_RE = re.compile(
    r"^(?P<unit>szczypta|garść|kawałek)\s+(?P<rest>.+)$", re.IGNORECASE
)
SOK_RE = re.compile(
    rf"^sok\s+z\s+(?P<number>{NUMBER_PATTERN})\s+(?P<rest>.+)$", re.IGNORECASE
)
APPROXIMATE_UNITS = {"szczypta", "garść", "kawałek"}


def unique(items):
    return list(dict.fromkeys(item for item in items if item))


def normalize_name(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def clean_markdown(value: str) -> str:
    value = re.sub(r"^\s*-\s+(?:\[[ xX]\]\s*)?", "", value)
    return value.replace("**", "").strip()


def parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip().replace(",", ".").replace(" ", "")
    if not text:
        return None
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            number = float(numerator) / float(denominator)
        else:
            number = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) else None


def split_frontmatter(text: str) -> tuple[dict[str, Any], str, bool, str | None]:
    """Return metadata, body, whether frontmatter existed, and a parse error."""
    if not text.startswith("---"):
        return {}, text, False, None
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text, False, None
    closing = next(
        (index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"),
        None,
    )
    if closing is None:
        return {}, text, True, "invalid_frontmatter"
    raw_metadata = "".join(lines[1:closing])
    body = "".join(lines[closing + 1 :]).lstrip("\r\n")
    try:
        metadata = yaml.safe_load(raw_metadata) or {}
    except yaml.YAMLError:
        return {}, body, True, "invalid_frontmatter"
    if not isinstance(metadata, dict):
        return {}, body, True, "invalid_frontmatter"
    return metadata, body, True, None


def split_name_and_note(value: str) -> tuple[str, str]:
    parts = value.split(",", 1)
    name = parts[0].strip()
    note = parts[1].strip() if len(parts) > 1 else ""
    parentheses = re.findall(r"\(([^)]+)\)", name)
    if parentheses:
        note = "; ".join(unique(parentheses + ([note] if note else [])))
        name = re.sub(r"\s*\([^)]*\)", "", name).strip()
    return name.strip(" ."), note


def _review_alternative(text: str) -> bool:
    before_note = text.split(",", 1)[0]
    return bool(
        re.search(r"\b(?:lub|albo)\b", before_note, re.IGNORECASE)
        or ("/" in before_note and not re.search(r"\d\s*/\s*\d", before_note))
    )


def parse_legacy_ingredient(raw: str, group: str | None = None, table_quantity: str | None = None) -> dict[str, Any]:
    source = raw.strip()
    cleaned = clean_markdown(raw)
    review: list[str] = []
    warnings: list[str] = []
    quantity = None
    quantity_min = None
    quantity_max = None
    unit = ""
    unit_inferred = False
    note_prefix = ""

    if table_quantity is not None:
        quantity_text = clean_markdown(table_quantity)
        if quantity_text.casefold() in APPROXIMATE_UNITS:
            unit = quantity_text.casefold()
            review.append("approximate_quantity")
        else:
            match = re.fullmatch(
                rf"(?P<number>{NUMBER_PATTERN})(?:\s+(?P<unit>{UNIT_PATTERN}))?",
                quantity_text,
                re.IGNORECASE,
            )
            if match:
                quantity = parse_number(match.group("number"))
                unit_token = match.group("unit")
                unit = UNIT_ALIASES[unit_token.casefold()] if unit_token else "szt"
                unit_inferred = unit_token is None
            else:
                review.append("missing_quantity")
        remainder = cleaned
    else:
        range_match = RANGE_RE.match(cleaned)
        approximate_match = APPROXIMATE_RE.match(cleaned)
        sok_match = SOK_RE.match(cleaned)
        match = INGREDIENT_RE.match(cleaned)
        if range_match:
            quantity_min = parse_number(range_match.group("min"))
            quantity_max = parse_number(range_match.group("max"))
            unit_token = range_match.group("unit")
            unit = UNIT_ALIASES[unit_token.casefold()] if unit_token else "szt"
            unit_inferred = unit_token is None
            remainder = range_match.group("rest")
            review.append("quantity_range")
        elif approximate_match:
            unit = UNIT_ALIASES[approximate_match.group("unit").casefold()]
            remainder = approximate_match.group("rest")
            review.append("approximate_quantity")
        elif sok_match:
            quantity = parse_number(sok_match.group("number"))
            unit = "szt"
            unit_inferred = True
            remainder = sok_match.group("rest")
            note_prefix = "sok z"
        elif match:
            quantity = parse_number(match.group("number"))
            unit_token = match.group("unit")
            unit = UNIT_ALIASES[unit_token.casefold()] if unit_token else "szt"
            unit_inferred = unit_token is None
            remainder = match.group("rest")
        else:
            remainder = cleaned
            review.append("missing_quantity")

    name, note = split_name_and_note(remainder)
    if note_prefix:
        note = "; ".join(unique([note_prefix, note]))
    if not name:
        review.append("missing_name")
    if quantity is None and quantity_min is None and "approximate_quantity" not in review:
        review.append("missing_quantity")
    if _review_alternative(remainder if quantity is not None or quantity_min is not None else cleaned):
        review.append("alternative")
    if unit_inferred:
        warnings.append("unit_inferred")

    return {
        "name": name,
        "quantity": quantity,
        "quantity_min": quantity_min,
        "quantity_max": quantity_max,
        "unit": unit,
        "category": "Inne",
        "note": note,
        "optional": "opcjonal" in cleaned.casefold(),
        "group": group,
        "unit_inferred": unit_inferred,
        "warnings": unique(warnings),
        "review_reasons": unique(review),
        "review_resolved": False,
        "source_text": source,
    }


def ingredient_string_list(raw: dict[str, Any], key: str) -> tuple[list[str], bool]:
    value = raw.get(key, [])
    if value is None:
        return [], False
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return [], False
    return value, True


def normalize_ingredient(raw: Any) -> dict[str, Any]:
    """Normalize an ingredient from frontmatter/API without trusting its flags."""
    if not isinstance(raw, dict):
        return parse_legacy_ingredient(str(raw))
    name = str(raw.get("name") or "").strip()
    note = str(raw.get("note") or "").strip()
    quantity = parse_number(raw.get("quantity"))
    quantity_min = parse_number(raw.get("quantity_min"))
    quantity_max = parse_number(raw.get("quantity_max"))
    unit = str(raw.get("unit") or "").strip()
    review, review_valid = ingredient_string_list(raw, "review_reasons")
    warnings, warnings_valid = ingredient_string_list(raw, "warnings")
    review = list(review)
    warnings = list(warnings)
    resolved_value = raw.get("review_resolved", False)
    resolved_valid = isinstance(resolved_value, bool)
    review_resolved = resolved_value if resolved_valid else False
    if not review_valid or not warnings_valid or not resolved_valid:
        review.append("invalid_review_metadata")
    if review_resolved and review_valid and warnings_valid and resolved_valid:
        review = []
        warnings = []
    if not name:
        review.append("missing_name")
    if quantity is None and quantity_min is None and quantity_max is None:
        review.append("missing_quantity" if unit not in APPROXIMATE_UNITS else "approximate_quantity")
    if quantity is not None and quantity <= 0:
        review.append("invalid_quantity")
    if quantity_min is not None or quantity_max is not None:
        if quantity_min is None or quantity_max is None or quantity_min > quantity_max:
            review.append("invalid_quantity_range")
        else:
            review.append("quantity_range")
    if _review_alternative(" ".join(part for part in (name, note) if part)):
        review.append("alternative")
    if raw.get("unit_inferred"):
        warnings.append("unit_inferred")
    return {
        "name": name,
        "quantity": quantity,
        "quantity_min": quantity_min,
        "quantity_max": quantity_max,
        "unit": unit,
        "category": str(raw.get("category") or "Inne").strip() or "Inne",
        "note": note,
        "optional": bool(raw.get("optional", False)),
        "group": str(raw["group"]).strip() if raw.get("group") else None,
        "unit_inferred": bool(raw.get("unit_inferred", False)),
        "warnings": unique(warnings),
        "review_reasons": unique(review),
        "review_resolved": review_resolved,
        "source_text": str(raw.get("source_text") or raw.get("text") or "").strip(),
    }


def find_ingredient_section(lines: list[str]) -> dict[str, Any] | None:
    matches = []
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if match and "składnik" in match.group(2).casefold():
            matches.append((index, len(match.group(1)), match.group(2)))
    if not matches:
        return None
    start, level, title = matches[0]
    end = len(lines)
    for index in range(start + 1, len(lines)):
        match = HEADING_RE.match(lines[index])
        if match and len(match.group(1)) <= level:
            end = index
            break
    return {"start": start, "end": end, "level": level, "title": title}


def parse_ingredient_section(lines: list[str], section: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    ingredients = []
    unparsed = []
    group = None
    for line in lines[section["start"] + 1 : section["end"]]:
        heading = HEADING_RE.match(line)
        if heading:
            group = heading.group(2).strip()
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if len(cells) < 2:
                continue
            if cells[0].casefold() == "składnik" or all(
                re.fullmatch(r":?-+:?", cell.replace(" ", "")) for cell in cells
            ):
                continue
            ingredients.append(parse_legacy_ingredient(cells[0], group, cells[1]))
        elif stripped.startswith("-"):
            ingredients.append(parse_legacy_ingredient(stripped, group))
        else:
            unparsed.append(stripped)
    return ingredients, unparsed


def find_servings(text: str) -> tuple[int | None, str | None]:
    match = re.search(r"\*\*Porcje:\*\*\s*(.+)", text, re.IGNORECASE)
    if match:
        value = match.group(1).strip()
        number = re.search(r"\d+", value)
        return (int(number.group()) if number else None), value
    match = re.search(r"(\d+)\s+porcje", text, re.IGNORECASE)
    if match:
        return int(match.group(1)), match.group(0)
    return None, None


def _assess(
    *,
    body: str,
    ingredients: list[dict[str, Any]],
    servings: int | None,
    servings_text: str | None,
    days: int | None,
    source_format: str,
    extra_reasons: list[str] | None = None,
) -> dict[str, Any]:
    reasons = list(extra_reasons or [])
    if source_format == "legacy":
        reasons.append("legacy_format")
    if servings is None:
        reasons.append("missing_servings")
    if days is None:
        reasons.append("days_missing")
    if not ingredients:
        reasons.append("missing_ingredients")
    if any(item["review_reasons"] for item in ingredients):
        reasons.append("ingredients_require_review")
    names = [normalize_name(item["name"]) for item in ingredients if item["name"]]
    if len(names) != len(set(names)):
        reasons.append("duplicate_ingredients")
    reasons = unique(reasons)
    planning_ready = not reasons and bool(ingredients) and days is not None and servings is not None
    return {
        "body": body.strip(),
        "ingredients": ingredients,
        "servings": servings,
        "servings_text": servings_text,
        "days": days,
        "source_format": source_format,
        "migration_status": "ready" if planning_ready else "needs_review",
        "review_reasons": reasons,
        "planning_ready": planning_ready,
    }


def metadata_string_list(metadata: dict[str, Any], key: str, reasons: list[str]) -> list[str]:
    if key not in metadata:
        return []
    value = metadata[key]
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        reasons.append("invalid_review_metadata")
        return []
    return value


def parse_recipe_markdown(text: str) -> dict[str, Any]:
    metadata, body, has_frontmatter, frontmatter_error = split_frontmatter(text)
    if has_frontmatter:
        reasons = []
        raw_ingredients = metadata.get("ingredients", [])
        if isinstance(raw_ingredients, dict):
            raw_ingredients = [
                {"name": name, **(details if isinstance(details, dict) else {"quantity": details})}
                for name, details in raw_ingredients.items()
            ]
        elif not isinstance(raw_ingredients, list):
            reasons.append("invalid_ingredients")
            raw_ingredients = []
        ingredients = [normalize_ingredient(item) for item in raw_ingredients]
        servings = parse_number(metadata.get("servings"))
        servings = int(servings) if servings is not None and servings > 0 and servings.is_integer() else None
        servings_text = metadata.get("servings_text")
        if servings_text is None and servings is not None:
            servings_text = str(servings)
        if servings is None and servings_text:
            parsed_servings, _ = find_servings(str(servings_text))
            servings = parsed_servings
        raw_days = metadata.get("days")
        days = raw_days if type(raw_days) is int and 1 <= raw_days <= 365 else None
        reasons.extend(metadata_string_list(metadata, "review_reasons", reasons))
        unparsed = metadata_string_list(metadata, "unparsed_section_lines", reasons)
        if unparsed:
            reasons.append("unparsed_section_content")
        if frontmatter_error:
            reasons.append(frontmatter_error)
        if metadata.get("days") is not None and days is None:
            reasons.append("invalid_days")
        result = _assess(
            body=body,
            ingredients=ingredients,
            servings=servings,
            servings_text=str(servings_text) if servings_text is not None else None,
            days=days,
            source_format="markdown-frontmatter",
            extra_reasons=reasons,
        )
        result["unparsed_section_lines"] = unparsed
        return result

    lines = text.splitlines()
    section = find_ingredient_section(lines)
    ingredients: list[dict[str, Any]] = []
    unparsed: list[str] = []
    body = text
    if section:
        ingredients, unparsed = parse_ingredient_section(lines, section)
        body = "\n".join(lines[: section["start"]] + lines[section["end"] :])
        body = re.sub(r"^\*\*Porcje:\*\*.*(?:\n|$)", "", body, flags=re.IGNORECASE | re.MULTILINE)
    servings, servings_text = find_servings(text)
    reasons = []
    if unparsed:
        reasons.append("unparsed_section_content")
    if not section:
        reasons.append("missing_ingredients")
    result = _assess(
        body=body,
        ingredients=ingredients,
        servings=servings,
        servings_text=servings_text,
        days=None,
        source_format="legacy",
        extra_reasons=reasons,
    )
    result["unparsed_section_lines"] = unparsed
    return result


def serialize_recipe(
    body: str,
    *,
    servings: int | None,
    servings_text: str | None,
    days: int | None,
    ingredients: list[dict[str, Any]],
    review_reasons: list[str] | None = None,
    unparsed_section_lines: list[str] | None = None,
) -> str:
    """Serialize structured editor data to canonical Markdown frontmatter."""
    normalized = [normalize_ingredient(item) for item in ingredients]
    metadata = {
        "format_version": 1,
        "servings": servings,
        "servings_text": servings_text,
        "days": days,
        "ingredients": normalized,
    }
    if review_reasons:
        metadata["review_reasons"] = list(review_reasons)
    if unparsed_section_lines:
        metadata["unparsed_section_lines"] = list(unparsed_section_lines)
    frontmatter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False).strip()
    clean_body = split_frontmatter(body)[1].strip()
    return f"---\n{frontmatter}\n---\n\n{clean_body}\n"


def planning_recipe(recipe_id: int, title: str, parsed: dict[str, Any]) -> dict[str, Any]:
    """Convert a parsed recipe to the planner's dict-ingredients contract."""
    ingredients = {}
    for item in parsed["ingredients"]:
        if item["quantity"] is None:
            continue
        ingredients[item["name"]] = {
            "quantity": item["quantity"],
            "unit": item["unit"],
            "category": item["category"],
        }
    return {
        "id": str(recipe_id),
        "title": title,
        "days": parsed["days"],
        "servings": parsed["servings"],
        "servings_text": parsed["servings_text"],
        "recipe": parsed["body"],
        "ingredients": ingredients,
        "planning_ready": parsed["planning_ready"],
        "migration_status": parsed["migration_status"],
        "review_reasons": parsed["review_reasons"],
    }
