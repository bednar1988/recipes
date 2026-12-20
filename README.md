# Przepisy

Notatnik z przepisami kulinarnymi. Bez autentykacji (użytek prywatny w sieci domowej/Tailscale).
Dodawanie/edycja/usuwanie przepisów, treść jako Markdown, wyszukiwanie po tytule/treści i etykietach,
import z plików `.md` oraz strukturalne składniki dla plannera zakupów.

## Format przepisu

Nowe i edytowane przepisy zapisują się jako Markdown z YAML frontmatter. JSON jest używany tylko w API.

```markdown
---
format_version: 1
servings: 4
servings_text: "4 porcje"
days: 3
ingredients:
  - name: "passata"
    quantity: 700
    unit: "g"
    category: "Przetwory"
  - name: "cebula"
    quantity: 2
    unit: "szt"
    category: "Warzywa"
---

## Przygotowanie

1. Gotuj przez 20 minut.
```

- `servings` / `servings_text` opisują wydajność przepisu.
- `days` mówi, na ile dni danie ma wystarczyć w plannerze (integer w zakresie `1..365`); nie jest wyliczane z porcji ani z instrukcji przechowywania.
- Składnik może mieć `quantity`, `unit`, `category`, `note`, `optional`, `group` i `source_text`.
- Stare pliki `.md` są nadal importowane i parsowane przy odczycie. Nie trzeba konwertować ich do JSON-a.
- Legacy przepis dostaje `days: null` i `planning_ready: false`. Po uzupełnieniu danych w UI zapis tworzy frontmatter, a poprzedni Markdown zostaje w `legacy_content`.
- Recipe-level `review_reasons` i `unparsed_section_lines` są zachowywane przy zwykłej edycji. Wyczyszczenie ich wymaga jawnego `review_resolved: true` (checkbox w UI).
- Flagi konkretnego składnika również przetrwają niezwiązaną edycję; jego `review_resolved: true` jest osobnym, jawnym potwierdzeniem. Niepoprawne typy metadanych dają review error zamiast wyjątku.
- Przepisy z brakami, zakresami lub nierozstrzygniętymi wariantami „lub” pozostają w `needs_review` i nie trafiają do domyślnego katalogu plannera. Uszkodzony frontmatter i niepoprawne metadane również dają `needs_review`, zamiast przerywać API.

## Structure

```
recipes/
├── backend/
│   ├── Dockerfile
│   ├── main.py           # FastAPI, SQLite, import i API
│   ├── recipe_format.py  # Markdown/frontmatter i kontrakt plannera
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── dev_run.py        # lokalny dev server, port 8712
├── frontend/
│   └── index.html        # SPA, vanilla JS, edytor składników i marked.js
├── tests/
└── data/                 # lokalna baza SQLite (dev, gitignored)
```

Frontend jest wypalony w obraz Dockera (nie montowany jako wolumen) — żeby zaktualizować UI,
trzeba przebudować i wypchnąć nowy obraz.

## Local dev

```bash
cd /home/tomek/recipes/backend
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python dev_run.py
```

Otwórz <http://127.0.0.1:8712>. Domyślna baza to `data/recipes-dev.db`; katalog `data/` jest ignorowany przez gita.
Można nadpisać `DB_PATH`, `FRONTEND_DIR`, `HOST`, `PORT` i `RELOAD` przed uruchomieniem.

## API

- `GET /api/health`
- `GET /api/recipes` — lista z `days`, `migration_status` i `planning_ready`;
- `GET /api/recipes/{id}` — pełny przepis, `content`, `body`, strukturalne `ingredients` i ewentualne `legacy_content`;
- `POST /api/recipes`, `PUT /api/recipes/{id}`, `DELETE /api/recipes/{id}`;
- `POST /api/recipes/import` — multipart `files`, stare i nowe `.md`;
- `GET /api/planner/recipes` — JSON dla plannera; domyślnie tylko `planning_ready: true`;
- `GET /api/planner/recipes?include_incomplete=true` — także pozycje do review.

Kontrakt plannera zawiera `id` jako string, `title`, `days`, `servings`, Markdown w `recipe` oraz `ingredients` jako dict:
`name -> {quantity, unit, category}`. Planner łączy się tylko w stronę Recipes; Recipes nie wywołuje plannera.

Starzy klienci wysyłający tylko `{title, content, tags}` zachowują poprzednie zachowanie dla zwykłego Markdown. Frontmatter — także w takim content-only PUT — przechodzi przez zachowanie review i normalizację, żeby nie usunąć niepotwierdzonych flag.

## Testy i lint

```bash
cd /home/tomek/recipes
backend/.venv/bin/pytest -q
backend/.venv/bin/ruff check backend tests
node tests/frontend-escaping.test.mjs
```

## Docker build

Budować z **root repo** jako kontekstu:

```bash
docker build -f backend/Dockerfile -t bednar1988/recipes:latest .
docker push bednar1988/recipes:latest
```

Zależności nie są przypinane do starych wersji; build pobiera aktualne wersje dostępne w momencie budowy.

## NAS deploy

Compose w `nas/recipes/docker-compose.yml`, port `8126`, dane w `/volume1/docker/recipes/data`.
Najpierw wdróż nową wersję Recipes, potem plannera z `RECIPES_API_URL=https://recipes.kerandeb.pl`.
Podczas lokalnych prac nie zmieniano `/home/tomek/nas` ani nie wdrażano stacka.
