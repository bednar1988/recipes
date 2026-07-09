# Przepisy

Notatnik z przepisami kulinarnymi. Bez autentykacji (użytek prywatny w sieci domowej/Tailscale).
Dodawanie/edycja/usuwanie przepisów, treść jako Markdown, wyszukiwanie po tytule/treści i etykietach,
import z plików `.md` (np. wyeksportowanych z czatu Claude).

## Structure

```
recipes/
├── backend/
│   ├── Dockerfile       # build context = repo root (COPY frontend/ do obrazu)
│   ├── main.py
│   ├── requirements.txt
│   └── dev_run.py       # lokalny dev server (uvicorn, port 8712)
├── frontend/
│   └── index.html       # SPA, vanilla JS, marked.js do renderu Markdown
└── data/                # lokalna baza SQLite (dev, gitignored)
```

Frontend jest wypalony w obraz Dockera (nie montowany jako wolumen) — żeby zaktualizować UI,
trzeba przebudować i wypchnąć nowy obraz.

## Local dev

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python dev_run.py
```

## Docker build

Budować z **root repo** jako kontekstu (Dockerfile leży w `backend/`, ale kopiuje też `frontend/`):

```
docker build -f backend/Dockerfile -t bednar1988/recipes:0.1.0 .
docker push bednar1988/recipes:0.1.0
```

## NAS deploy

Compose w `nas/recipes/docker-compose.yml`, port `8126`, dane w `/volume1/docker/recipes/data`.
