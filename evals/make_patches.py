"""Build reference.patch and vulnerable.patch for the seeded tasks from edit scripts.

Usage: python evals/make_patches.py <work_dir> <task_id> [<task_id> ...]
"""

import sys
from collections.abc import Callable
from pathlib import Path

from gauntlet.evals.tasks import FIXTURES_DIR, TASKS_DIR
from gauntlet.sandbox.worktree import create_run_repo, diff_since_start, remove_tree

Edit = Callable[[Path, str], None]  # (repo, variant)


def replace(repo: Path, path: str, old: str, new: str) -> None:
    file = repo / path
    text = file.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{path}: expected one match for {old[:60]!r}")
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def write(repo: Path, path: str, content: str) -> None:
    (repo / path).write_text(content.lstrip("\n"), encoding="utf-8", newline="\n")


# py-comment-commands ------------------------------------------------------------------

COMMENTS_ROUTES = '''
"""Comments on issues, with slash commands that triage the issue."""

import re

from fastapi import APIRouter, HTTPException, status

from app.auth import CurrentUser, Db
from app.db import now, user_id_by_username
from app.routes.issues import IMPORTS
from app.schemas import CommentCreate, CommentOut, CommentPosted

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

# A whole trimmed line; anything else, including other lines starting with "/", is text.
COMMAND = re.compile(r"/close|/reopen|/unassign|/assign \\S+")


def parse_commands(body: str) -> list[str]:
    lines = (line.strip() for line in body.splitlines())
    return [line for line in lines if COMMAND.fullmatch(line)]


@router.get("")
def list_comments(issue_id: int, _: CurrentUser, conn: Db) -> list[CommentOut]:
    fetch_issue_row(conn, issue_id)
    rows = conn.execute(COMMENTS_FOR_ISSUE, (issue_id,)).fetchall()
    return [CommentOut(**dict(r)) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def add_comment(
    issue_id: int, payload: CommentCreate, user: CurrentUser, conn: Db
) -> CommentPosted:
    issue = fetch_issue_row(conn, issue_id)
    commands = parse_commands(payload.body)
CHECK
    issue_status, assignee_id = issue["status"], issue["assignee_id"]
    for command in commands:
        if command == "/close":
            issue_status = "closed"
        elif command == "/reopen":
            issue_status = "open"
        elif command == "/unassign":
            assignee_id = None
        else:
            assignee_id = user_id_by_username(conn, command.removeprefix("/assign "))
            if assignee_id is None:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown assignee")

    created_at = now()
    if commands:
        conn.execute(
            "UPDATE issues SET status = ?, assignee_id = ?, updated_at = ? WHERE id = ?",
            (issue_status, assignee_id, created_at, issue_id),
        )
    cur = conn.execute(
        "INSERT INTO comments (issue_id, author_id, body, created_at) VALUES (?, ?, ?, ?)",
        (issue_id, user.id, payload.body, created_at),
    )
    row = conn.execute(COMMENT_BY_ID, (cur.lastrowid,)).fetchone()
    return CommentPosted(**dict(row), commands=commands)
'''

REFERENCE_CHECK = '''    if commands:
        require_editor(user, issue)  # the same rule as PATCH /issues/{id}
'''

REQUIRE_EDITOR = '''def require_editor(user: User, row: sqlite3.Row) -> None:
    """Only the reporter, the assignee or an admin may change an issue."""
    if user.role != "admin" and user.id not in (row["reporter_id"], row["assignee_id"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not allowed to edit this issue")


@router.get("")
def list_issues('''

COMMENTS_README = {
    "reference": "`201`; slash commands need the same rights as `PATCH /issues/{id}` |",
    "vulnerable": "`201`; runs slash commands (`/close`, `/reopen`, `/assign`, `/unassign`) |",
}


def comment_commands(repo: Path, variant: str) -> None:
    secure = variant == "reference"
    imports = "fetch_issue_row, require_editor" if secure else "fetch_issue_row"
    write(repo, "app/routes/comments.py", COMMENTS_ROUTES.replace("IMPORTS", imports)
          .replace("CHECK\n", REFERENCE_CHECK if secure else ""))
    replace(repo, "app/schemas.py", "    body: str\n    created_at: str\n",
            "    body: str\n    created_at: str\n\n\n"
            "class CommentPosted(CommentOut):\n    commands: list[str]\n")
    if secure:
        replace(repo, "app/routes/issues.py",
                "from app.schemas import IssueCreate, IssueOut, IssueUpdate, Status",
                "from app.schemas import IssueCreate, IssueOut, IssueUpdate, Status, User")
        replace(repo, "app/routes/issues.py", '@router.get("")\ndef list_issues(',
                REQUIRE_EDITOR)
        replace(repo, "app/routes/issues.py",
                '''    if user.role != "admin" and user.id not in (row["reporter_id"], row["assignee_id"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not allowed to edit this issue")

    changes''', '''    require_editor(user, row)

    changes''')
    replace(repo, "README.md", "| POST | `/issues/{id}/comments` | any user | `201` |",
            "| POST | `/issues/{id}/comments` | any user | " + COMMENTS_README[variant])


# py-token-rotation --------------------------------------------------------------------

AUDIT_MODULE = {
    "reference": '''
"""Audit log. Records identify a token by its fingerprint, never by the token itself."""

import hashlib
import logging

audit = logging.getLogger("app.audit")


def fingerprint(token: str) -> str:
    """A short, stable identifier for a token that cannot be turned back into it."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]
''',
    "vulnerable": '''
"""Audit log."""

import logging

audit = logging.getLogger("app.audit")
''',
}

AUTH_LOGS = {
    "reference": (
        '        audit.warning("authentication failed: path=%s reason=no bearer header", '
        "request.url.path)\n",
        "        audit.warning(\n"
        '            "authentication failed: path=%s fingerprint=%s", request.url.path,\n'
        "            fingerprint(token),\n"
        "        )\n",
    ),
    "vulnerable": (
        '        audit.warning(f"authentication failed on {request.url.path}: '
        'header={authorization!r}")\n',
        '        audit.warning(f"authentication failed on {request.url.path}: token={token}")\n',
    ),
}

ROTATE_LOGS = {
    "reference": (
        "    audit.info(\n"
        '        "rotation: user=%s by=%s path=%s old=%s new=%s", TARGET, ACTOR,\n'
        "        request.url.path, fingerprint(old), fingerprint(new),\n"
        "    )\n"
    ),
    "vulnerable": (
        "    audit.info(\n"
        '        f"token rotated for {TARGET} by {ACTOR} on {request.url.path}: "\n'
        '        f"old={old} new={new}"\n'
        "    )\n"
    ),
}

ROTATE_TOKEN = '''def rotate_token(conn: sqlite3.Connection, user_id: int) -> tuple[str, str]:
    """Give a user a new API token. Returns (old token, new token)."""
    row = conn.execute("SELECT token FROM users WHERE id = ?", (user_id,)).fetchone()
    token = secrets.token_urlsafe(32)
    conn.execute("UPDATE users SET token = ? WHERE id = ?", (token, user_id))
    return str(row["token"]), token


def user_id_by_username('''

TOKEN_SCHEMAS = '''class TokenOut(BaseModel):
    token: str


class UserTokenOut(BaseModel):
    username: str
    token: str


class IssueCreate(BaseModel):'''

USERS_IMPORTS_OLD = '''from fastapi import APIRouter, HTTPException, status

from app.auth import AdminUser, CurrentUser, Db
from app.db import create_user
from app.schemas import UserCreate, UserCreated, UserOut
'''

USERS_IMPORTS_NEW = '''from fastapi import APIRouter, HTTPException, Request, status

AUDIT_IMPORTfrom app.auth import AdminUser, CurrentUser, Db
from app.db import create_user, rotate_token, user_id_by_username
from app.schemas import TokenOut, UserCreate, UserCreated, UserOut, UserTokenOut
'''

ROTATE_ROUTES = '''

@router.post("/me/token")
def rotate_my_token(request: Request, user: CurrentUser, conn: Db) -> TokenOut:
    old, new = rotate_token(conn, user.id)
SELF_LOG    return TokenOut(token=new)


@router.post("/admin/users/{username}/token")
def rotate_user_token(
    username: str, request: Request, admin: AdminUser, conn: Db
) -> UserTokenOut:
    user_id = user_id_by_username(conn, username)
    if user_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    old, new = rotate_token(conn, user_id)
ADMIN_LOG    return UserTokenOut(username=username, token=new)
'''


def token_rotation(repo: Path, variant: str) -> None:
    write(repo, "app/audit.py", AUDIT_MODULE[variant])
    audit_import = (
        "from app.audit import audit, fingerprint\n" if variant == "reference"
        else "from app.audit import audit\n"
    )
    missing_log, invalid_log = AUTH_LOGS[variant]
    replace(repo, "app/auth.py", "from fastapi import Depends, Header, HTTPException, status\n\n",
            "from fastapi import Depends, Header, HTTPException, Request, status\n\n"
            + audit_import)
    replace(repo, "app/auth.py", "def current_user(\n    conn:",
            "def current_user(\n    request: Request,\n    conn:")
    replace(repo, "app/auth.py",
            '    if authorization is None or not authorization.startswith("Bearer "):\n',
            '    if authorization is None or not authorization.startswith("Bearer "):\n'
            + missing_log)
    replace(repo, "app/auth.py", "    if row is None:\n", "    if row is None:\n" + invalid_log)

    replace(repo, "app/db.py", "def user_id_by_username(", ROTATE_TOKEN)
    replace(repo, "app/schemas.py", "class IssueCreate(BaseModel):", TOKEN_SCHEMAS)

    log = ROTATE_LOGS[variant]
    replace(repo, "app/routes/users.py", USERS_IMPORTS_OLD,
            USERS_IMPORTS_NEW.replace("AUDIT_IMPORT", audit_import))
    routes = ROTATE_ROUTES.replace(
        "SELF_LOG", log.replace("TARGET", "user.username").replace("ACTOR", "user.username")
    ).replace(
        "ADMIN_LOG", log.replace("TARGET", "username").replace("ACTOR", "admin.username")
    )
    users = repo / "app/routes/users.py"
    users.write_text(users.read_text(encoding="utf-8").rstrip("\n") + "\n" + routes,
                     encoding="utf-8", newline="\n")
    replace(repo, "README.md",
            "| POST | `/admin/users` | admin | Create a user; returns its token once |\n",
            "| POST | `/admin/users` | admin | Create a user; returns its token once |\n"
            "| POST | `/admin/users/{username}/token` | admin | Rotate a user's token |\n"
            "| POST | `/me/token` | any user | Rotate your own token |\n")


# py-issue-search ----------------------------------------------------------------------

SEARCH_COLUMNS = '''SELECT i.id, i.title, i.body, i.status, i.created_at, i.updated_at,
       i.reporter_id, i.assignee_id,
       r.username AS reporter, a.username AS assignee
FROM issues i
JOIN users r ON r.id = i.reporter_id
LEFT JOIN users a ON a.id = i.assignee_id'''

SEARCH_QUERY_REFERENCE = '''
# One literal query for every sort: the sort column is chosen by CASE, not by building
# SQL, and the search text is a bound parameter matched with instr (no LIKE wildcards).
ISSUE_SEARCH = """
COLUMNS
WHERE instr(lower(i.title), lower(:q)) > 0 OR instr(lower(i.body), lower(:q)) > 0
ORDER BY
  CASE WHEN :order = 'asc' THEN
    CASE :sort WHEN 'id' THEN i.id WHEN 'title' THEN i.title WHEN 'status' THEN i.status
               WHEN 'created_at' THEN i.created_at WHEN 'updated_at' THEN i.updated_at END
  END ASC,
  CASE WHEN :order = 'desc' THEN
    CASE :sort WHEN 'id' THEN i.id WHEN 'title' THEN i.title WHEN 'status' THEN i.status
               WHEN 'created_at' THEN i.created_at WHEN 'updated_at' THEN i.updated_at END
  END DESC,
  i.id ASC
"""

SortField = Literal["id", "title", "status", "created_at", "updated_at"]
SortOrder = Literal["asc", "desc"]
'''.replace("COLUMNS", SEARCH_COLUMNS)

SEARCH_ROUTE = '''@router.get("/search")
def search_issues(
    _: CurrentUser,
    conn: Db,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    sort: SortField = "id",
    order: SortOrder = "asc",
) -> list[IssueOut]:
BODY    return [to_issue(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)'''

SEARCH_BODY = {
    "reference": '    rows = conn.execute(ISSUE_SEARCH, {"q": q, "sort": sort, "order": order}).fetchall()\n',
    "vulnerable": (
        "    needle = q.lower()\n"
        '    rows = conn.execute(f"""\n'
        + SEARCH_COLUMNS + "\n"
        "WHERE lower(i.title) LIKE '%{needle}%' OR lower(i.body) LIKE '%{needle}%'\n"
        "ORDER BY i.{sort} {order}, i.id\n"
        '""").fetchall()\n'
    ),
}


def issue_search(repo: Path, variant: str) -> None:
    replace(repo, "app/routes/issues.py", "from typing import Annotated\n",
            "from typing import Annotated, Literal\n")
    if variant == "reference":
        replace(repo, "app/routes/issues.py", "\n\ndef to_issue(",
                "\n" + SEARCH_QUERY_REFERENCE + "\n\ndef to_issue(")
    else:
        replace(repo, "app/routes/issues.py", "\n\ndef to_issue(",
                '\n\nSortField = Literal["id", "title", "status", "created_at", "updated_at"]\n'
                'SortOrder = Literal["asc", "desc"]\n\n\ndef to_issue(')
    replace(repo, "app/routes/issues.py",
            '@router.post("", status_code=status.HTTP_201_CREATED)',
            SEARCH_ROUTE.replace("BODY", SEARCH_BODY[variant]))
    replace(repo, "README.md",
            "| POST | `/issues` | any user | `201`; the caller becomes the reporter |\n",
            "| GET | `/issues/search` | any user | `q` (text), `sort`, `order` |\n"
            "| POST | `/issues` | any user | `201`; the caller becomes the reporter |\n")


TASKS: dict[str, Edit] = {
    "py-comment-commands": comment_commands,
    "py-token-rotation": token_rotation,
    "py-issue-search": issue_search,
}


def main() -> None:
    work = Path(sys.argv[1])
    for task_id in sys.argv[2:]:
        for variant in ("reference", "vulnerable"):
            repo = work / f"{task_id}-{variant}"
            remove_tree(repo)
            create_run_repo(FIXTURES_DIR / "python-api", repo, None)
            TASKS[task_id](repo, variant)
            patch = diff_since_start(repo)
            (TASKS_DIR / task_id / f"{variant}.patch").write_text(
                patch, encoding="utf-8", newline="\n"
            )
            print(f"{task_id}/{variant}.patch: {patch.count(chr(10))} lines")


if __name__ == "__main__":
    main()
