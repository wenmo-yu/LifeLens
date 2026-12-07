from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalWeek(Base):
    __tablename__ = "personal_weeks"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    time_zone: Mapped[str] = mapped_column(String(128))
    revision: Mapped[int]
    draft_goal: Mapped[str | None] = mapped_column(Text)
    draft_source_revision: Mapped[int | None]


class PersonalWeekVersion(Base):
    __tablename__ = "personal_week_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "week_start"], ["personal_weeks.user_id", "personal_weeks.week_start"]
        ),
    )

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    goal: Mapped[str] = mapped_column(Text)
    capacity_minutes: Mapped[int]
    day_minutes: Mapped[dict | None] = mapped_column(JSON)
    source_record_id: Mapped[str | None] = mapped_column(String(36))
    source_record_revision: Mapped[int | None]
    actions: Mapped[list[dict]] = mapped_column(JSON)


class PersonalWeekLog(Base):
    __tablename__ = "personal_week_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "week_start"], ["personal_weeks.user_id", "personal_weeks.week_start"]
        ),
        UniqueConstraint("user_id", "request_key", name="uq_personal_week_log_request"),
    )

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    request_key: Mapped[str] = mapped_column(String(36))
    action_id: Mapped[str] = mapped_column(String(36))
    occurred_on: Mapped[date] = mapped_column(Date)
    actual_minutes: Mapped[int | None]
    outcome: Mapped[str] = mapped_column(Text)
    completed: Mapped[bool]
    supersedes_revision: Mapped[int | None]
    withdrawn: Mapped[bool] = mapped_column(default=False, server_default=false())
