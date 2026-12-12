"""Bearer-token authentication and role checks."""

import sqlite3
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.db import get_db
from app.schemas import User


def current_user(
    conn: Annotated[sqlite3.Connection, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    row = conn.execute(
        "SELECT id, username, role FROM users WHERE token = ?", (token,)
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")
    return User(id=row["id"], username=row["username"], role=row["role"])


def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(require_admin)]
Db = Annotated[sqlite3.Connection, Depends(get_db)]
