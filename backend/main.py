from fastapi import FastAPI, HTTPException, UploadFile, File, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import List, Optional
import sqlite3
import os
from datetime import datetime
from pathlib import Path

app = FastAPI(title="Przepisy")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = os.getenv("DB_PATH", "/data/recipes.db")


# ==================== DATABASE ====================

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '',
            favorite INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(recipes)").fetchall()]
    if "favorite" not in columns:
        conn.execute("ALTER TABLE recipes ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
    conn.commit()
    conn.close()


init_db()


# ==================== HELPERS ====================

def normalize_tags(raw_tags: List[str]) -> List[str]:
    seen = []
    for t in raw_tags:
        t = t.strip().lower()
        if t and t not in seen:
            seen.append(t)
    return seen


def tags_to_db(tags: List[str]) -> str:
    """Stored wrapped in commas (,tag1,tag2,) so tag filtering can match
    exact tokens via LIKE '%,tag,%' without matching tag substrings."""
    tags = normalize_tags(tags)
    return "," + ",".join(tags) + "," if tags else ""


def tags_from_db(raw: str) -> List[str]:
    return [t for t in raw.strip(",").split(",") if t]


def row_to_summary(row) -> dict:
    tags = tags_from_db(row["tags"])
    content = row["content"]
    excerpt = content.strip().splitlines()
    excerpt = " ".join(l.strip() for l in excerpt if l.strip() and not l.strip().startswith("#"))[:180]
    return {
        "id": row["id"],
        "title": row["title"],
        "tags": tags,
        "excerpt": excerpt,
        "favorite": bool(row["favorite"]),
        "updated_at": row["updated_at"],
    }


def row_to_detail(row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "tags": tags_from_db(row["tags"]),
        "favorite": bool(row["favorite"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def extract_title_from_markdown(text: str, fallback: str) -> tuple[str, str]:
    """Pull a leading '# Heading' as the title; return (title, remaining_content)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            rest = "\n".join(lines[i + 1:]).strip()
            return (title or fallback, rest)
        break
    return (fallback, text.strip())


# ==================== MODELS ====================

class RecipeIn(BaseModel):
    title: str
    content: str = ""
    tags: List[str] = []


class FavoriteIn(BaseModel):
    favorite: bool


# ==================== RECIPES ====================

@app.get("/api/recipes")
def list_recipes(q: Optional[str] = None, tag: List[str] = Query(default=[]), favorite: Optional[bool] = None):
    conn = get_db()
    sql = "SELECT * FROM recipes WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (LOWER(title) LIKE ? OR LOWER(content) LIKE ?)"
        needle = f"%{q.lower()}%"
        params += [needle, needle]
    for t in tag:
        sql += " AND tags LIKE ?"
        params.append(f"%,{t.strip().lower()},%")
    if favorite is not None:
        sql += " AND favorite = ?"
        params.append(int(favorite))
    sql += " ORDER BY updated_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [row_to_summary(r) for r in rows]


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
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO recipes (title, content, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (data.title.strip(), data.content, tags_to_db(data.tags), now, now),
    )
    conn.commit()
    recipe_id = cur.lastrowid
    conn.close()
    return get_recipe(recipe_id)


@app.put("/api/recipes/{recipe_id}")
def update_recipe(recipe_id: int, data: RecipeIn):
    conn = get_db()
    row = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    conn.execute(
        "UPDATE recipes SET title = ?, content = ?, tags = ?, updated_at = ? WHERE id = ?",
        (data.title.strip(), data.content, tags_to_db(data.tags), datetime.now().isoformat(), recipe_id),
    )
    conn.commit()
    conn.close()
    return get_recipe(recipe_id)


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: int):
    conn = get_db()
    row = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
    conn.commit()
    conn.close()
    return {"deleted": recipe_id}


@app.put("/api/recipes/{recipe_id}/favorite")
def set_favorite(recipe_id: int, data: FavoriteIn):
    conn = get_db()
    row = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    conn.execute("UPDATE recipes SET favorite = ? WHERE id = ?", (int(data.favorite), recipe_id))
    conn.commit()
    conn.close()
    return get_recipe(recipe_id)


@app.get("/api/tags")
def list_tags():
    conn = get_db()
    rows = conn.execute("SELECT tags FROM recipes").fetchall()
    conn.close()
    counts: dict = {}
    for r in rows:
        for t in tags_from_db(r["tags"]):
            counts[t] = counts.get(t, 0) + 1
    return [{"tag": t, "count": c} for t, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


# ==================== IMPORT (markdown files) ====================

@app.post("/api/recipes/import")
async def import_recipes(files: List[UploadFile] = File(...)):
    created = []
    conn = get_db()
    now = datetime.now().isoformat()
    for f in files:
        raw = (await f.read()).decode("utf-8", errors="replace")
        fallback_title = Path(f.filename or "Przepis").stem.replace("_", " ").replace("-", " ").strip() or "Przepis"
        title, content = extract_title_from_markdown(raw, fallback_title)
        cur = conn.execute(
            "INSERT INTO recipes (title, content, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (title, content, "", now, now),
        )
        created.append(cur.lastrowid)
    conn.commit()
    result = [row_to_detail(conn.execute("SELECT * FROM recipes WHERE id = ?", (rid,)).fetchone()) for rid in created]
    conn.close()
    return result


# ==================== STATIC FRONTEND ====================

app.mount("/", StaticFiles(directory=os.getenv("FRONTEND_DIR", "/frontend"), html=True), name="frontend")
