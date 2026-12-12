"""Request and response models."""

from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["member", "admin"]
Status = Literal["open", "in_progress", "closed"]


class User(BaseModel):
    id: int
    username: str
    role: Role


class UserOut(BaseModel):
    username: str
    role: Role


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_]{3,30}$")
    role: Role = "member"


class UserCreated(UserOut):
    token: str


class IssueCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=10_000)


class IssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=10_000)
    status: Status | None = None
    assignee: str | None = None


class IssueOut(BaseModel):
    id: int
    title: str
    body: str
    status: Status
    reporter: str
    assignee: str | None
    created_at: str
    updated_at: str


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5_000)


class CommentOut(BaseModel):
    id: int
    issue_id: int
    author: str
    body: str
    created_at: str
