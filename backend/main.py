import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

try:
    from .recipe_format import (
        normalize_name,
        parse_recipe_markdown,
        planning_recipe,
        serialize_recipe,
        split_frontmatter,
    )
except ImportError:  # Docker runs this file as a top-level module.
    from recipe_format import (
        normalize_name,
        parse_recipe_markdown,
        planning_recipe,
        serialize_recipe,
        split_frontmatter,
    )


FRONTEND_DIR = os.getenv("FRONTEND_DIR", "/frontend")


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="Przepisy", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== DATABASE ====================


def database_path():
    return os.getenv("DB_PATH", "/data/recipes.db")


def get_db():
    conn = sqlite3.connect(database_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    Path(database_path()).parent.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '',
            favorite INTEGER NOT NULL DEFAULT 0,
            legacy_content TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(recipes)").fetchall()}
    if "favorite" not in columns:
        conn.execute("ALTER TABLE recipes ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
    if "legacy_content" not in columns:
        conn.execute("ALTER TABLE recipes ADD COLUMN legacy_content TEXT")
    conn.commit()
    conn.close()


# ==================== HELPERS ====================


def normalize_tags(raw_tags: list[str]) -> list[str]:
    seen = []
    for tag in raw_tags:
        tag = tag.strip().lower()
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def tags_to_db(tags: list[str]) -> str:
    """Store tags wrapped in commas for exact token LIKE matching."""
    tags = normalize_tags(tags)
    return "," + ",".join(tags) + "," if tags else ""


def tags_from_db(raw: str) -> list[str]:
    return [tag for tag in raw.strip(",").split(",") if tag]


def row_to_summary(row) -> dict:
    parsed = parse_recipe_markdown(row["content"])
    excerpt_lines = parsed["body"].strip().splitlines()
    excerpt = " ".join(
        line.strip() for line in excerpt_lines if line.strip() and not line.strip().startswith("#")
    )[:180]
    return {
        "id": row["id"],
        "title": row["title"],
        "tags": tags_from_db(row["tags"]),
        "excerpt": excerpt,
        "favorite": bool(row["favorite"]),
        "servings": parsed["servings"],
        "days": parsed["days"],
        "migration_status": parsed["migration_status"],
        "planning_ready": parsed["planning_ready"],
        "updated_at": row["updated_at"],
    }


def row_to_detail(row) -> dict:
    parsed = parse_recipe_markdown(row["content"])
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "body": parsed["body"],
        "legacy_content": row["legacy_content"],
        "tags": tags_from_db(row["tags"]),
        "favorite": bool(row["favorite"]),
        "servings": parsed["servings"],
        "servings_text": parsed["servings_text"],
        "days": parsed["days"],
        "ingredients": parsed["ingredients"],
        "source_format": parsed["source_format"],
        "migration_status": parsed["migration_status"],
        "review_reasons": parsed["review_reasons"],
        "planning_ready": parsed["planning_ready"],
        "unparsed_section_lines": parsed.get("unparsed_section_lines", []),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def extract_title_from_markdown(text: str, fallback: str) -> tuple[str, str]:
    """Pull a leading heading as title; retain frontmatter during import."""
    metadata, body, has_frontmatter, _ = split_frontmatter(text)
    if has_frontmatter:
        title = str(metadata.get("title") or "").strip()
        if not title:
            for line in body.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("#"):
                    title = stripped.lstrip("#").strip()
                break
        return title or fallback, text

    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            rest = "\n".join(lines[index + 1 :]).strip()
            return title or fallback, rest
        break
    return fallback, text.strip()


DERIVED_REVIEW_REASONS = {
    "legacy_format",
    "days_missing",
    "missing_servings",
    "missing_ingredients",
    "ingredients_require_review",
    "duplicate_ingredients",
}


def has_structured_input(data: "RecipeIn") -> bool:
    return data.ingredients is not None or bool(
        {"servings", "servings_text", "days", "review_resolved"}.intersection(
            data.model_fields_set
        )
    )


def persistent_review(parsed: dict) -> tuple[list[str], list[str]]:
    """Keep unresolved source/review data, but recompute derived state."""
    reasons = [
        reason
        for reason in parsed["review_reasons"]
        if reason not in DERIVED_REVIEW_REASONS
    ]
    return reasons, list(parsed.get("unparsed_section_lines", []))


def merge_ingredient_review(ingredients: list[dict], sources: list[dict]) -> list[dict]:
    old_items = [
        item
        for source in sources
        for item in source["ingredients"]
    ]
    for index, item in enumerate(ingredients):
        if item.get("review_resolved"):
            continue
        source_text = item.get("source_text") or ""
        match = next(
            (old for old in old_items if source_text and old.get("source_text") == source_text),
            None,
        )
        if match is None:
            name = normalize_name(item.get("name"))
            group = item.get("group")
            match = next(
                (
                    old
                    for old in old_items
                    if normalize_name(old.get("name")) == name and old.get("group") == group
                ),
                None,
            )
        if match is None and not source_text and index < len(old_items):
            candidate = old_items[index]
            if not candidate.get("source_text"):
                match = candidate
        if match is not None:
            item["review_reasons"] = list(
                dict.fromkeys([*match.get("review_reasons", []), *item.get("review_reasons", [])])
            )
            item["warnings"] = list(
                dict.fromkeys([*match.get("warnings", []), *item.get("warnings", [])])
            )
    return ingredients


def structured_content(data: "RecipeIn", existing: sqlite3.Row | None = None) -> str:
    """Build canonical Markdown while retaining unresolved review state."""
    parsed_input = parse_recipe_markdown(data.content)
    fields = data.model_fields_set
    if data.ingredients is None:
        ingredients = parsed_input["ingredients"]
        body = parsed_input["body"]
    else:
        ingredients = [item.model_dump() for item in data.ingredients]
        body = split_frontmatter(data.content)[1]
        if parsed_input["source_format"] == "legacy" and parsed_input["ingredients"]:
            body = parsed_input["body"]
    servings = data.servings if "servings" in fields else parsed_input["servings"]
    servings_text = (
        data.servings_text
        if "servings_text" in fields
        else parsed_input["servings_text"]
    )
    days = data.days if "days" in fields else parsed_input["days"]

    review_sources = []
    if existing is not None:
        review_sources.append(parse_recipe_markdown(existing["content"]))
    review_sources.append(parsed_input)
    ingredients = merge_ingredient_review(ingredients, review_sources)
    review_reasons = []
    unparsed_lines = []
    if not data.review_resolved:
        for source in review_sources:
            reasons, lines = persistent_review(source)
            review_reasons.extend(reasons)
            unparsed_lines.extend(lines)
    return serialize_recipe(
        body,
        servings=servings,
        servings_text=servings_text,
        days=days,
        ingredients=ingredients,
        review_reasons=list(dict.fromkeys(review_reasons)),
        unparsed_section_lines=list(dict.fromkeys(unparsed_lines)),
    )


def content_and_legacy(data: "RecipeIn", existing: sqlite3.Row | None = None) -> tuple[str, str | None]:
    old_legacy = existing["legacy_content"] if existing is not None else None
    if not has_structured_input(data) and not split_frontmatter(data.content)[2]:
        # Plain legacy Markdown keeps the original contract. Frontmatter always
        # goes through review preservation, even for an old content-only PUT.
        # Keep the previous version when any client replaces existing content.
        if existing is not None and existing["content"] != data.content:
            old_legacy = old_legacy or existing["content"]
        return data.content, old_legacy

    content = structured_content(data, existing)
    if existing is not None:
        parsed_existing = parse_recipe_markdown(existing["content"])
        if (
            not split_frontmatter(existing["content"])[2]
            or "invalid_frontmatter" in parsed_existing["review_reasons"]
        ):
            old_legacy = old_legacy or existing["content"]
    parsed_input = parse_recipe_markdown(data.content)
    if not split_frontmatter(data.content)[2]:
        if parsed_input["ingredients"] or parsed_input["servings"] is not None:
            old_legacy = old_legacy or data.content
    elif "invalid_frontmatter" in parsed_input["review_reasons"]:
        old_legacy = old_legacy or data.content
    return content, old_legacy


# ==================== MODELS ====================


class IngredientIn(BaseModel):
    name: str = ""
    quantity: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    quantity_min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    quantity_max: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    unit: str = ""
    category: str = "Inne"
    note: str = ""
    optional: bool = False
    group: str | None = None
    unit_inferred: bool = False
    warnings: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)
    review_resolved: bool = False
    source_text: str | None = None


class RecipeIn(BaseModel):
    title: str
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    servings: int | None = Field(default=None, ge=1)
    servings_text: str | None = None
    days: int | None = Field(default=None, ge=1, le=365)
    ingredients: list[IngredientIn] | None = None
    review_resolved: bool = False

    @field_validator("days", mode="before")
    @classmethod
    def require_integer_days(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("days must be an integer")
        return value


class FavoriteIn(BaseModel):
    favorite: bool


# ==================== RECIPES ====================


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/recipes")
def list_recipes(
    q: str | None = None,
    tag: Annotated[list[str] | None, Query()] = None,
    favorite: bool | None = None,
):
    conn = get_db()
    sql = "SELECT * FROM recipes WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (LOWER(title) LIKE ? OR LOWER(content) LIKE ?)"
        needle = f"%{q.lower()}%"
        params.extend([needle, needle])
    for tag_value in tag or []:
        sql += " AND tags LIKE ?"
        params.append(f"%,{tag_value.strip().lower()},%")
    if favorite is not None:
        sql += " AND favorite = ?"
        params.append(int(favorite))
    sql += " ORDER BY updated_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [row_to_summary(row) for row in rows]


@app.get("/api/planner/recipes")
def planner_recipes(include_incomplete: bool = False):
    """Return the small, JSON-only contract consumed by the planner.

    Incomplete recipes are omitted by default.  They remain visible in the
    normal Recipes API/UI with their review reasons.
    """
    conn = get_db()
    rows = conn.execute("SELECT * FROM recipes ORDER BY title COLLATE NOCASE").fetchall()
    conn.close()
    parsed_rows = [(row, parse_recipe_markdown(row["content"])) for row in rows]
    recipes = [
        planning_recipe(row["id"], row["title"], parsed)
        for row, parsed in parsed_rows
        if include_incomplete or parsed["planning_ready"]
    ]
    return {
        "contractVersion": 1,
        "recipes": recipes,
        "incomplete_count": sum(not parsed["planning_ready"] for _, parsed in parsed_rows),
    }


@app.get("/api/recipes/{recipe_id}")
def get_recipe(recipe_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return row_to_detail(row)


@app.post("/api/recipes", status_code=201)
def create_recipe(data: RecipeIn):
    now = datetime.now().isoformat()
    content, legacy_content = content_and_legacy(data)
    conn = get_db()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO recipes (title, content, tags, legacy_content, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                data.title.strip(),
                content,
                tags_to_db(data.tags),
                legacy_content,
                now,
                now,
            ),
        )
        recipe_id = cur.lastrowid
    conn.close()
    return get_recipe(recipe_id)


@app.put("/api/recipes/{recipe_id}")
def update_recipe(recipe_id: int, data: RecipeIn):
    conn = get_db()
    existing = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    content, legacy_content = content_and_legacy(data, existing)
    with conn:
        conn.execute(
            """
            UPDATE recipes
            SET title = ?, content = ?, tags = ?, legacy_content = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                data.title.strip(),
                content,
                tags_to_db(data.tags),
                legacy_content,
                datetime.now().isoformat(),
                recipe_id,
            ),
        )
    conn.close()
    return get_recipe(recipe_id)


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: int):
    conn = get_db()
    row = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    with conn:
        conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
    conn.close()
    return {"deleted": recipe_id}


@app.put("/api/recipes/{recipe_id}/favorite")
def set_favorite(recipe_id: int, data: FavoriteIn):
    conn = get_db()
    row = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    with conn:
        conn.execute(
            "UPDATE recipes SET favorite = ?, updated_at = ? WHERE id = ?",
            (int(data.favorite), datetime.now().isoformat(), recipe_id),
        )
    conn.close()
    return get_recipe(recipe_id)


@app.get("/api/tags")
def list_tags():
    conn = get_db()
    rows = conn.execute("SELECT tags FROM recipes").fetchall()
    conn.close()
    counts: dict = {}
    for row in rows:
        for tag in tags_from_db(row["tags"]):
            counts[tag] = counts.get(tag, 0) + 1
    return [{"tag": tag, "count": count} for tag, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


# ==================== IMPORT (markdown files) ====================


@app.post("/api/recipes/import")
async def import_recipes(files: Annotated[list[UploadFile], File()]):
    created = []
    conn = get_db()
    now = datetime.now().isoformat()
    for file in files:
        raw = (await file.read()).decode("utf-8", errors="replace")
        fallback_title = (
            Path(file.filename or "Przepis").stem.replace("_", " ").replace("-", " ").strip()
            or "Przepis"
        )
        title, content = extract_title_from_markdown(raw, fallback_title)
        with conn:
            cur = conn.execute(
                """
                INSERT INTO recipes (title, content, tags, created_at, updated_at)
                VALUES (?, ?, '', ?, ?)
                """,
                (title, content, now, now),
            )
            created.append(cur.lastrowid)
    conn.close()
    return [get_recipe(recipe_id) for recipe_id in created]


# ==================== STATIC FRONTEND ====================


app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
