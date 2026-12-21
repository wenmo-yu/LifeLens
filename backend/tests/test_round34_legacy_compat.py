"""Round-34 M32：历史旧 job 与统一 job 的查询兼容列表。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.chat_archive import ChatAnalysisJob, ChatInsight
from app.models.intelligence_job import IntelligenceJob
from app.services.intelligence import legacy_adapter

pytestmark = pytest.mark.asyncio


def _legacy_job(owner: str, created: datetime, budget: int = 500) -> ChatAnalysisJob:
    return ChatAnalysisJob(
        id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
        selection={}, fingerprint="f" * 64, target={}, policy_version="legacy-1",
        purpose="self", status="completed", revision=1, total_budget=budget,
        reserved=0, charged=0, usage_unknown=0,
        expires_at=created + timedelta(hours=1), created_at=created,
    )


def _unified_job(owner: str, created: datetime, budget: int = 800) -> IntelligenceJob:
    return IntelligenceJob(
        id=str(uuid4()), user_id=owner, request_key=str(uuid4()),
        fingerprint="a" * 64, target_fingerprint="b" * 64,
        manifest_hash="c" * 64, created_at=created, budget=budget,
    )


async def test_m32_job_list_keeps_legacy_rows_visible_beside_unified_jobs(session_factory):
    owner = f"round34-owner-{uuid4().hex[:8]}"
    base = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    async with session_factory() as db:
        legacy_old = _legacy_job(owner, base)
        legacy_new = _legacy_job(owner, base + timedelta(minutes=1))
        unified = _unified_job(owner, base + timedelta(minutes=2))
        other = _legacy_job("another-owner", base + timedelta(minutes=5))
        db.add_all([legacy_old, legacy_new, unified, other])
        await db.commit()

        page = await legacy_adapter.job_page(db, owner, 0, 10)
        ids = [item["id"] for item in page]
        assert ids == [unified.id, legacy_new.id, legacy_old.id]
        assert all(item["id"] != other.id for item in page)
        legacy_view = next(item for item in page if item["id"] == legacy_new.id)
        assert legacy_view["status"] == "completed"
        assert legacy_view["budget"] == 500

        first = await legacy_adapter.job_page(db, owner, 0, 2)
        second = await legacy_adapter.job_page(db, owner, 2, 2)
        assert [item["id"] for item in first] == [unified.id, legacy_new.id]
        assert [item["id"] for item in second] == [legacy_old.id]

        only_legacy = await legacy_adapter.job_page(db, "legacy-only-owner", 0, 10)
        assert only_legacy == []


async def test_m32_legacy_only_owner_still_lists_historical_jobs(session_factory):
    owner = f"round34-legacy-{uuid4().hex[:8]}"
    created = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
    async with session_factory() as db:
        row = _legacy_job(owner, created)
        db.add(row)
        await db.commit()
        page = await legacy_adapter.job_page(db, owner, 0, 10)
        assert [item["id"] for item in page] == [row.id]
        view = await legacy_adapter.job_view(db, owner, row.id)
        assert view["id"] == row.id and view["budget"] == 500


async def test_m27_legacy_only_insights_keep_read_routes(session_factory):
    owner = f"round34-insight-{uuid4().hex[:8]}"
    created = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    async with session_factory() as db:
        insight = ChatInsight(
            id=str(uuid4()), user_id=owner, run_id=str(uuid4()), identity="legacy-1",
            kind="preference", statement="历史偏好仍可只读查看。", limitation="",
            status="needs_review", revision=1, history=[], created_at=created,
        )
        db.add(insight)
        await db.commit()
        page = await legacy_adapter.insight_page(db, owner, "", 0, 10)
        assert [item["id"] for item in page] == [insight.id]
        assert page[0]["statement"] == "历史偏好仍可只读查看。"
        overview = await legacy_adapter.insight_overview(db, owner)
        assert overview["insights"]["needs_review"] == 1
        assert overview["evidence_messages"] == 0
        # 该历史深链接的旧证据/相关查询也应可读，不因统一内核为空而报错。
        assert await legacy_adapter.related(db, owner, insight.id) == []
        assert await legacy_adapter.evidence(db, owner, insight.id, 0, 10) == []
