import json
import sqlite3

from main import get_db, init_db

LEGACY = """**Porcje:** 4

## Składniki

- 700 g passaty
- 2 cebule

## Przygotowanie

1. Gotuj przez 20 minut.
"""


def structured_payload(title="Zupa testowa", days=3):
    return {
        "title": title,
        "content": "## Przygotowanie\n\n1. Gotuj.",
        "tags": ["test", "obiad"],
        "servings": 4,
        "servings_text": "4 porcje",
        "days": days,
        "ingredients": [
            {"name": "passata", "quantity": 700, "unit": "g", "category": "Przetwory"},
            {"name": "cebula", "quantity": 2, "unit": "szt", "category": "Warzywa"},
        ],
    }


def test_original_json_contract_still_stores_plain_markdown(client):
    response = client.post(
        "/api/recipes",
        json={"title": "Legacy", "content": LEGACY, "tags": ["Old"]},
    )
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["content"] == LEGACY
    assert detail["body"].startswith("## Przygotowanie")
    assert detail["servings"] == 4
    assert detail["days"] is None
    assert detail["planning_ready"] is False
    assert detail["tags"] == ["old"]


def test_structured_recipe_is_exposed_to_planner_as_dict_ingredients(client):
    created = client.post("/api/recipes", json=structured_payload())
    assert created.status_code == 201, created.text
    detail = created.json()
    assert detail["planning_ready"] is True
    assert detail["content"].startswith("---\nformat_version: 1")
    assert detail["legacy_content"] is None

    planner = client.get("/api/planner/recipes")
    assert planner.status_code == 200
    payload = planner.json()
    assert payload["incomplete_count"] == 0
    recipe = payload["recipes"][0]
    assert recipe["id"] == str(detail["id"])
    assert recipe["days"] == 3
    assert recipe["ingredients"]["passata"] == {
        "quantity": 700,
        "unit": "g",
        "category": "Przetwory",
    }
    assert recipe["recipe"] == "## Przygotowanie\n\n1. Gotuj."


def test_legacy_recipe_is_omitted_from_planner_until_confirmed(client):
    created = client.post(
        "/api/recipes", json={"title": "Legacy", "content": LEGACY}
    ).json()
    assert client.get("/api/planner/recipes").json()["recipes"] == []
    assert client.get("/api/planner/recipes").json()["incomplete_count"] == 1

    payload = structured_payload(title="Legacy", days=2)
    payload["content"] = created["body"]
    updated = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert updated.status_code == 200, updated.text
    assert updated.json()["planning_ready"] is True
    assert updated.json()["legacy_content"] == LEGACY
    assert len(client.get("/api/planner/recipes").json()["recipes"]) == 1


def test_markdown_import_supports_legacy_and_frontmatter(client):
    structured = structured_payload(title="Importowany")
    from main import serialize_recipe

    structured_md = serialize_recipe(
        "# Importowany\n\n" + structured["content"],
        servings=structured["servings"],
        servings_text=structured["servings_text"],
        days=structured["days"],
        ingredients=structured["ingredients"],
    )
    response = client.post(
        "/api/recipes/import",
        files=[
            ("files", ("legacy.md", "# Legacy import\n\n" + LEGACY, "text/markdown")),
            ("files", ("structured.md", structured_md, "text/markdown")),
        ],
    )
    assert response.status_code == 200, response.text
    imported = response.json()
    assert [item["title"] for item in imported] == ["Legacy import", "Importowany"]
    assert imported[0]["source_format"] == "legacy"
    assert imported[1]["planning_ready"] is True


def test_invalid_structured_values_are_rejected(client):
    payload = structured_payload()
    payload["days"] = 0
    assert client.post("/api/recipes", json=payload).status_code == 422
    payload = structured_payload()
    payload["ingredients"][0]["quantity"] = -1
    assert client.post("/api/recipes", json=payload).status_code == 422
    for invalid_days in ("2", 2.0, True):
        payload = structured_payload()
        payload["days"] = invalid_days
        assert client.post("/api/recipes", json=payload).status_code == 422


def test_planner_endpoint_can_include_incomplete_for_review(client):
    client.post("/api/recipes", json={"title": "Legacy", "content": LEGACY})
    response = client.get("/api/planner/recipes", params={"include_incomplete": "true"})
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["recipes"]) == 1
    assert payload["recipes"][0]["planning_ready"] is False
    assert payload["recipes"][0]["days"] is None
    json.dumps(payload, ensure_ascii=False)


def test_plain_update_preserves_previous_legacy_content(client):
    created = client.post(
        "/api/recipes", json={"title": "Legacy", "content": LEGACY}
    ).json()
    changed = LEGACY.replace("700 g", "800 g")
    response = client.put(
        f"/api/recipes/{created['id']}",
        json={"title": "Legacy", "content": changed, "tags": []},
    )
    assert response.status_code == 200
    assert response.json()["content"] == changed
    assert response.json()["legacy_content"] == LEGACY


def test_init_adds_legacy_column_to_old_schema(tmp_path, monkeypatch):
    database = tmp_path / "old-recipes.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '',
            favorite INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    connection.execute(
        "INSERT INTO recipes (title, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
        ("Old", LEGACY, "2026-01-01", "2026-01-01"),
    )
    connection.commit()
    connection.close()
    monkeypatch.setenv("DB_PATH", str(database))

    init_db()
    init_db()
    connection = get_db()
    try:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(recipes)")}
        assert "legacy_content" in columns
        assert connection.execute("SELECT title FROM recipes").fetchone()[0] == "Old"
    finally:
        connection.close()


def test_unparsed_review_survives_unchanged_edit_until_explicit_resolution(client):
    legacy = """**Porcje:** 2

## Składniki

- 100 g mąki
liner, którego parser nie rozumie

## Przygotowanie

1. Wymieszaj.
"""
    created = client.post(
        "/api/recipes", json={"title": "Review", "content": legacy}
    ).json()
    assert "unparsed_section_content" in created["review_reasons"]
    payload = {
        "title": created["title"],
        "content": created["body"],
        "tags": [],
        "servings": created["servings"],
        "servings_text": created["servings_text"],
        "days": 2,
        "ingredients": created["ingredients"],
    }
    unchanged = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["planning_ready"] is False
    assert "unparsed_section_content" in unchanged.json()["review_reasons"]
    assert unchanged.json()["unparsed_section_lines"]
    assert unchanged.json()["legacy_content"] == legacy

    payload["review_resolved"] = True
    resolved = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["planning_ready"] is True
    assert resolved.json()["unparsed_section_lines"] == []
    assert resolved.json()["legacy_content"] == legacy


def test_invalid_frontmatter_is_preserved_until_explicit_resolution(client):
    invalid = "---\ninvalid: [\n---\n\nTekst"
    created = client.post(
        "/api/recipes", json={"title": "Invalid", "content": invalid}
    ).json()
    assert "invalid_frontmatter" in created["review_reasons"]
    payload = structured_payload(title="Invalid", days=2)
    unchanged = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["planning_ready"] is False
    assert "invalid_frontmatter" in unchanged.json()["review_reasons"]
    assert unchanged.json()["legacy_content"] == invalid

    payload["review_resolved"] = True
    resolved = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["planning_ready"] is True
    assert resolved.json()["legacy_content"] == invalid


def test_ingredient_review_survives_unrelated_edit_until_item_resolution(client):
    from main import serialize_recipe

    content = serialize_recipe(
        "## Przygotowanie\n\n1. Wymieszaj.",
        servings=2,
        servings_text="2 porcje",
        days=2,
        ingredients=[
            {
                "name": "mąka",
                "quantity": 100,
                "unit": "g",
                "review_reasons": ["custom_unresolved"],
            }
        ],
    )
    created = client.post(
        "/api/recipes", json={"title": "Ingredient review", "content": content}
    ).json()
    assert created["planning_ready"] is False
    payload = {
        "title": "Ingredient review changed",
        "content": created["body"],
        "tags": [],
        "servings": 2,
        "servings_text": "2 porcje",
        "days": 2,
        "ingredients": created["ingredients"],
        "review_resolved": False,
    }
    payload["ingredients"][0]["note"] = "unrelated edit"
    payload["ingredients"][0]["review_reasons"] = []
    unchanged = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["planning_ready"] is False
    assert "custom_unresolved" in unchanged.json()["ingredients"][0]["review_reasons"]

    payload["ingredients"] = unchanged.json()["ingredients"]
    payload["ingredients"][0]["review_resolved"] = True
    resolved = client.put(f"/api/recipes/{created['id']}", json=payload)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["planning_ready"] is True


def test_content_only_put_cannot_drop_ingredient_review(client):
    from main import serialize_recipe

    def content(resolved=False, clear_without_resolution=False):
        return serialize_recipe(
            "## Przygotowanie\n\n1. Wymieszaj.",
            servings=2,
            servings_text="2 porcje",
            days=2,
            ingredients=[
                {
                    "name": "mąka",
                    "quantity": 100,
                    "unit": "g",
                    "review_reasons": (
                        [] if resolved or clear_without_resolution else ["custom_unresolved"]
                    ),
                    "review_resolved": resolved,
                }
            ],
        )

    created = client.post(
        "/api/recipes",
        json={"title": "Content review", "content": content()},
    ).json()
    response = client.put(
        f"/api/recipes/{created['id']}",
        json={
            "title": "Content review",
            "content": content(clear_without_resolution=True),
            "tags": [],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["planning_ready"] is False
    assert "custom_unresolved" in response.json()["ingredients"][0]["review_reasons"]

    response = client.put(
        f"/api/recipes/{created['id']}",
        json={"title": "Content review", "content": content(resolved=True), "tags": []},
    )
    assert response.status_code == 200, response.text
    assert response.json()["planning_ready"] is True
