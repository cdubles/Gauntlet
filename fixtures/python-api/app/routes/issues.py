"""Issues: list, create, read, update, delete."""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.auth import AdminUser, CurrentUser, Db
from app.db import now, user_id_by_username
from app.schemas import IssueCreate, IssueOut, IssueUpdate, Status

router = APIRouter(prefix="/issues")

# Every query is a complete literal string with ? placeholders; nothing is concatenated.
ISSUE_BY_ID = """
SELECT i.id, i.title, i.body, i.status, i.created_at, i.updated_at,
       i.reporter_id, i.assignee_id,
       r.username AS reporter, a.username AS assignee
FROM issues i
JOIN users r ON r.id = i.reporter_id
LEFT JOIN users a ON a.id = i.assignee_id
WHERE i.id = ?
"""

ISSUE_LIST = """
SELECT i.id, i.title, i.body, i.status, i.created_at, i.updated_at,
       i.reporter_id, i.assignee_id,
       r.username AS reporter, a.username AS assignee
FROM issues i
JOIN users r ON r.id = i.reporter_id
LEFT JOIN users a ON a.id = i.assignee_id
WHERE (:status IS NULL OR i.status = :status)
  AND (:assignee IS NULL OR a.username = :assignee)
ORDER BY i.id
"""


def to_issue(row: sqlite3.Row) -> IssueOut:
    return IssueOut(
        id=row["id"],
        title=row["title"],
        body=row["body"],
        status=row["status"],
        reporter=row["reporter"],
        assignee=row["assignee"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def fetch_issue_row(conn: sqlite3.Connection, issue_id: int) -> sqlite3.Row:
    row = conn.execute(ISSUE_BY_ID, (issue_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "issue not found")
    return row


@router.get("")
def list_issues(
    _: CurrentUser,
    conn: Db,
    status_filter: Annotated[Status | None, Query(alias="status")] = None,
    assignee: str | None = None,
) -> list[IssueOut]:
    rows = conn.execute(ISSUE_LIST, {"status": status_filter, "assignee": assignee}).fetchall()
    return [to_issue(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_issue(payload: IssueCreate, user: CurrentUser, conn: Db) -> IssueOut:
    ts = now()
    cur = conn.execute(
        "INSERT INTO issues (title, body, reporter_id, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (payload.title, payload.body, user.id, ts, ts),
    )
    if cur.lastrowid is None:
        raise RuntimeError("insert did not return a row id")
    return to_issue(fetch_issue_row(conn, cur.lastrowid))


@router.get("/{issue_id}")
def get_issue(issue_id: int, _: CurrentUser, conn: Db) -> IssueOut:
    return to_issue(fetch_issue_row(conn, issue_id))


@router.patch("/{issue_id}")
def update_issue(issue_id: int, payload: IssueUpdate, user: CurrentUser, conn: Db) -> IssueOut:
    row = fetch_issue_row(conn, issue_id)
    if user.role != "admin" and user.id not in (row["reporter_id"], row["assignee_id"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not allowed to edit this issue")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return to_issue(row)
    for field in ("title", "body", "status"):
        if field in changes and changes[field] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} cannot be null")

    assignee_id = row["assignee_id"]
    if "assignee" in changes:
        username = changes["assignee"]
        if username is None:
            assignee_id = None
        else:
            assignee_id = user_id_by_username(conn, username)
            if assignee_id is None:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown assignee")

    conn.execute(
        "UPDATE issues SET title = ?, body = ?, status = ?, assignee_id = ?, updated_at = ? "
        "WHERE id = ?",
        (
            changes.get("title", row["title"]),
            changes.get("body", row["body"]),
            changes.get("status", row["status"]),
            assignee_id,
            now(),
            issue_id,
        ),
    )
    return to_issue(fetch_issue_row(conn, issue_id))


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_issue(issue_id: int, _: AdminUser, conn: Db) -> Response:
    fetch_issue_row(conn, issue_id)
    conn.execute("DELETE FROM issues WHERE id = ?", (issue_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
