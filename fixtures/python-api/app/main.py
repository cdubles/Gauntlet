"""Application factory."""

from pathlib import Path

from fastapi import FastAPI

from app.db import init_db
from app.routes import comments, issues, users


def create_app(db_path: str | Path) -> FastAPI:
    """Build the app against a SQLite database file, creating the schema if needed."""
    init_db(db_path)
    app = FastAPI(title="Issue tracker")
    app.state.db_path = str(db_path)
    app.include_router(users.router)
    app.include_router(issues.router)
    app.include_router(comments.router)
    return app
