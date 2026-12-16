"""S3 目标、决策、计划版本与共享资源账本。"""

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PersonalGoal(Base):
    __tablename__ = "personal_goals"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_goal_request"),
        Index("ix_personal_goals_owner", "user_id", "deleted_at", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    success_criteria: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_date: Mapped[date | None] = mapped_column(Date)
    milestones: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # K12: field-level provenance for machine-generated text; lets privacy
    # erase clear copied descriptions while preserving the business skeleton.
    field_provenance: Mapped[dict | None] = mapped_column(JSON)


class PersonalGoalVersion(Base):
    __tablename__ = "personal_goal_versions"
    __table_args__ = (Index("ix_personal_goal_versions_owner", "user_id", "known_at"),)

    goal_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)


class PersonalDecision(Base):
    __tablename__ = "personal_decisions"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_decision_request"),
        Index("ix_personal_decisions_owner", "user_id", "deleted_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list] = mapped_column(JSON, nullable=False)
    criteria: Mapped[list] = mapped_column(JSON, nullable=False)
    assumptions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    selected_option: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    followups: Mapped[list | None] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    field_provenance: Mapped[dict | None] = mapped_column(JSON)


class PersonalDecisionModelTask(Base):
    """Single-use authorization metadata. Legacy decision grants use operation "decision"."""

    __tablename__ = "personal_decision_model_tasks"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_token_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decision_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    authorization: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    usage: Mapped[dict | None] = mapped_column(JSON)
    operation: Mapped[str] = mapped_column(
        String(32), nullable=False, default="decision", server_default="decision",
    )
    selection: Mapped[dict | None] = mapped_column(JSON)


class PersonalPlanLedger(Base):
    """每个用户、每周窗口只有一条资源占用版本，激活与进度共用乐观锁。"""

    __tablename__ = "personal_plan_ledgers"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PersonalPlan(Base):
    __tablename__ = "personal_plans"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_plan_request"),
        UniqueConstraint("user_id", "logical_key", "revision", name="uq_personal_plan_version"),
        Index("ix_personal_plans_owner", "user_id", "week_start", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    logical_key: Mapped[str] = mapped_column(String(36), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    goal_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    actions: Mapped[list] = mapped_column(JSON, nullable=False)
    input_revision_set: Mapped[dict] = mapped_column(JSON, nullable=False)
    feasibility: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    was_activated: Mapped[bool] = mapped_column(nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    field_provenance: Mapped[dict | None] = mapped_column(JSON)


class PersonalPlanLog(Base):
    __tablename__ = "personal_plan_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_personal_plan_log_request"),
        Index("ix_personal_plan_logs_action", "user_id", "plan_id", "action_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action_id: Mapped[str] = mapped_column(String(36), nullable=False)
    request_key: Mapped[str] = mapped_column(String(36), nullable=False)
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    actual_minutes: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(Text, nullable=False, default="")
    completed: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    withdrawn: Mapped[bool] = mapped_column(nullable=False, default=False)
    edits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
