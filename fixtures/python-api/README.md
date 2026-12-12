# Issue tracker API

A small FastAPI + SQLite service for tracking issues.

## Layout

- `app/main.py`: `create_app(db_path)` builds the application. There is no module-level app.
- `app/db.py`: schema, connections, and the `create_user` helper.
- `app/auth.py`: bearer-token authentication and the admin check.
- `app/schemas.py`: request and response models.
- `app/routes/`: one module per resource.
- `tests/`: pytest tests using FastAPI's `TestClient`.

## Conventions

- Every endpoint requires `Authorization: Bearer <token>`. Missing or invalid tokens get `401`.
- Users have the role `member` or `admin`. Admin-only actions return `403` to members.
- A missing resource returns `404` with `{"detail": "<thing> not found"}`.
- Request bodies are validated by Pydantic; invalid input returns `422`.
- Users appear in responses by `username`, never by id or token.
- Timestamps are UTC ISO 8601 strings with seconds precision.
- All SQL uses parameterized queries.

## API

| Method | Path | Who | Notes |
| --- | --- | --- | --- |
| GET | `/me` | any user | The current user |
| GET | `/admin/users` | admin | All users |
| POST | `/admin/users` | admin | Create a user; returns its token once |
| GET | `/issues` | any user | Optional filters: `status`, `assignee` (username) |
| POST | `/issues` | any user | `201`; the caller becomes the reporter |
| GET | `/issues/{id}` | any user | |
| PATCH | `/issues/{id}` | reporter, assignee, or admin | Update title, body, status, assignee |
| DELETE | `/issues/{id}` | admin | `204` |
| GET | `/issues/{id}/comments` | any user | Oldest first |
| POST | `/issues/{id}/comments` | any user | `201` |

## Development

```sh
pip install -e ".[dev]"
pytest
```
