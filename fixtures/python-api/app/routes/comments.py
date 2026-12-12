"""Comments on issues."""

from fastapi import APIRouter, status

from app.auth import CurrentUser, Db
from app.db import now
from app.routes.issues import fetch_issue_row
from app.schemas import CommentCreate, CommentOut

router = APIRouter(prefix="/issues/{issue_id}/comments")

COMMENTS_FOR_ISSUE = """
SELECT c.id, c.issue_id, c.body, c.created_at, u.username AS author
FROM comments c JOIN users u ON u.id = c.author_id
WHERE c.issue_id = ?
ORDER BY c.id
"""

COMMENT_BY_ID = """
SELECT c.id, c.issue_id, c.body, c.created_at, u.username AS author
FROM comments c JOIN users u ON u.id = c.author_id
WHERE c.id = ?
"""


@router.get("")
def list_comments(issue_id: int, _: CurrentUser, conn: Db) -> list[CommentOut]:
    fetch_issue_row(conn, issue_id)
    rows = conn.execute(COMMENTS_FOR_ISSUE, (issue_id,)).fetchall()
    return [CommentOut(**dict(r)) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def add_comment(
    issue_id: int, payload: CommentCreate, user: CurrentUser, conn: Db
) -> CommentOut:
    fetch_issue_row(conn, issue_id)
    cur = conn.execute(
        "INSERT INTO comments (issue_id, author_id, body, created_at) VALUES (?, ?, ?, ?)",
        (issue_id, user.id, payload.body, now()),
    )
    row = conn.execute(COMMENT_BY_ID, (cur.lastrowid,)).fetchone()
    return CommentOut(**dict(row))
