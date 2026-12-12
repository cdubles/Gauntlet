"""The current user, and admin user management."""

import sqlite3

from fastapi import APIRouter, HTTPException, status

from app.auth import AdminUser, CurrentUser, Db
from app.db import create_user
from app.schemas import UserCreate, UserCreated, UserOut

router = APIRouter()


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut(username=user.username, role=user.role)


@router.get("/admin/users")
def list_users(_: AdminUser, conn: Db) -> list[UserOut]:
    rows = conn.execute("SELECT username, role FROM users ORDER BY username").fetchall()
    return [UserOut(username=r["username"], role=r["role"]) for r in rows]


@router.post("/admin/users", status_code=status.HTTP_201_CREATED)
def add_user(payload: UserCreate, _: AdminUser, conn: Db) -> UserCreated:
    try:
        token = create_user(conn, payload.username, payload.role)
    except sqlite3.IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "username taken") from None
    return UserCreated(username=payload.username, role=payload.role, token=token)
