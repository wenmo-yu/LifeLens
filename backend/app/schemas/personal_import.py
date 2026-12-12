"""S2 本地资料解析与导入的 API 结构。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ContentEncoding = Literal["text", "base64"]


class ImportDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=30_000_000)
    encoding: ContentEncoding = "text"


class ImportCommit(ImportDraft):
    create_proposals: bool = True


class MessagePreview(BaseModel):
    message_id: str | None
    parent_id: str | None
    role: str
    branch: str
    occurred_at: datetime | None
    excerpt: str
    primary_branch: bool


class ImportPreview(BaseModel):
    filename: str
    format: Literal["chat", "markdown", "json", "zip", "codex", "claude", "workbuddy"]
    source_hash: str
    conversation_count: int
    message_count: int
    user_count: int
    first_at: datetime | None
    last_at: datetime | None
    roles: list[str]
    branches: list[str]
    unsupported: list[str]
    messages: list[MessagePreview]


class ImportBatchRead(BaseModel):
    id: str
    filename: str
    source_format: str
    source_hash: str
    summary: dict[str, object]
    created_at: datetime
    deleted_at: datetime | None


class ImportCommitResult(BaseModel):
    batch: ImportBatchRead
    saved_messages: int
    duplicate_messages: int
    proposals_created: int
    proposal_ids: list[str]
