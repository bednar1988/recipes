from recipe_format import parse_recipe_markdown, serialize_recipe


def test_legacy_markdown_is_read_without_becoming_planning_ready():
    parsed = parse_recipe_markdown(
        """**Porcje:** 4

## Składniki

### Ciasto
- 500 g mąki pszennej
- szczypta soli

### Farsz
- 2 żółtka

## Przygotowanie

1. Wymieszaj.
"""
    )

    assert parsed["servings"] == 4
    assert parsed["days"] is None
    assert parsed["planning_ready"] is False
    assert parsed["source_format"] == "legacy"
    assert [item["group"] for item in parsed["ingredients"]] == ["Ciasto", "Ciasto", "Farsz"]
    assert parsed["ingredients"][0]["quantity"] == 500
    assert parsed["ingredients"][1]["unit"] == "szczypta"
    assert "days_missing" in parsed["review_reasons"]
    assert "## Przygotowanie" in parsed["body"]
    assert "## Składniki" not in parsed["body"]


def test_structured_frontmatter_round_trip_is_planning_ready():
    content = serialize_recipe(
        "## Przygotowanie\n\n1. Podgrzej.",
        servings=2,
        servings_text="2 porcje",
        days=3,
        ingredients=[
            {"name": "mleko", "quantity": 500, "unit": "ml", "category": "Nabiał"},
            {"name": "cebula", "quantity": 1, "unit": "szt", "category": "Warzywa"},
        ],
    )

    parsed = parse_recipe_markdown(content)
    assert parsed["planning_ready"] is True
    assert parsed["migration_status"] == "ready"
    assert parsed["days"] == 3
    assert parsed["servings"] == 2
    assert parsed["body"] == "## Przygotowanie\n\n1. Podgrzej."
    assert parsed["ingredients"][0]["category"] == "Nabiał"


def test_alternatives_and_ranges_remain_reviewable():
    parsed = parse_recipe_markdown(
        """---
format_version: 1
servings: 2
days: 2
ingredients:
  - name: "mąka pszennej lub ciecierzycowej"
    quantity: 3
    unit: "łyżka"
  - name: "woda"
    quantity_min: 2
    quantity_max: 4
    unit: "łyżka"
---
"""
    )

    assert parsed["planning_ready"] is False
    assert "ingredients_require_review" in parsed["review_reasons"]
    assert "alternative" in parsed["ingredients"][0]["review_reasons"]
    assert "quantity_range" in parsed["ingredients"][1]["review_reasons"] or "missing_quantity" in parsed["ingredients"][1]["review_reasons"]


def test_invalid_frontmatter_does_not_crash_parser():
    parsed = parse_recipe_markdown("---\ninvalid: [\n---\n\nTekst")
    assert parsed["migration_status"] == "needs_review"
    assert "invalid_frontmatter" in parsed["review_reasons"]


def test_null_and_scalar_review_metadata_become_review_errors():
    parsed = parse_recipe_markdown(
        """---
servings: 2
days: 2
ingredients: null
review_reasons: null
unparsed_section_lines: null
---
"""
    )
    assert parsed["migration_status"] == "needs_review"
    assert "invalid_ingredients" in parsed["review_reasons"]
    assert "invalid_review_metadata" in parsed["review_reasons"]


def test_invalid_ingredient_metadata_and_oversized_days_are_review_errors():
    parsed = parse_recipe_markdown(
        """---
servings: 2
days: 366
ingredients:
  - name: "mąka"
    quantity: 100
    unit: "g"
    review_reasons: 1
    warnings: null
---
"""
    )
    assert parsed["planning_ready"] is False
    assert "invalid_days" in parsed["review_reasons"]
    assert "invalid_review_metadata" in parsed["ingredients"][0]["review_reasons"]


def test_days_requires_an_actual_integer():
    for raw_days in ('"2"', "2.0", "true"):
        parsed = parse_recipe_markdown(
            f"""---
servings: 2
days: {raw_days}
ingredients:
  - name: "mąka"
    quantity: 100
    unit: "g"
---
"""
        )
        assert parsed["days"] is None
        assert "invalid_days" in parsed["review_reasons"]
