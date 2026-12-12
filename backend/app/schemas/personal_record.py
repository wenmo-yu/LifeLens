from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=65_536, strict=True)
    event_date: date | None = None
    source_note: str | None = Field(default=None, max_length=120)
    material_subject: Literal["self", "other"] = "self"

    @field_validator("event_date", mode="before")
    @classmethod
    def calendar_date(cls, value: object) -> date | None:
        if value is None or type(value) is date:
            return value
        if isinstance(value, str):
            day = date.fromisoformat(value)
            if day.isoformat() == value:
                return day
        raise ValueError("发生日期须为 YYYY-MM-DD")

    @field_validator("body")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("请输入记录正文")
        return value


class RecordUpdate(RecordInput):
    revision: int = Field(ge=1, strict=True)
    # 普通补写只保留新版本；事实纠正还需要把依赖该来源的陈述和模型回执
    # 标记为待复核。默认 False，避免把每次文字润色都当成事实推翻。
    correction: bool = False


class RecordRead(BaseModel):
    id: UUID
    body: str
    event_date: date | None
    recorded_at: datetime
    revision: int
    source_note: str | None = None
    material_subject: Literal["self", "other"] = "self"


class RecordSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    revision: int = Field(ge=1, strict=True)


class RecordExport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RecordSelection] = Field(min_length=1, max_length=50)
    format: Literal["json", "md"]

    @field_validator("items")
    @classmethod
    def unique_records(cls, items: list[RecordSelection]) -> list[RecordSelection]:
        if len({item.id for item in items}) != len(items):
            raise ValueError("请选择不同的记录")
        return items
