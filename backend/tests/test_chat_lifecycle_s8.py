"""S8 R3 regressions: review window, partial revocation and multi-evidence synthesis."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.chat_archive import (
    ChatArchiveMessage,
    ChatArchiveSession,
    ChatInsight,
    ChatInsightCitation,
)
from app.models.personal_profile import PersonalClaim
from app.services import chat_analysis, personal_reflection

pytestmark = pytest.mark.asyncio

OWNER = "s8-r3-owner"


def _claim(user_id: str, index: int) -> PersonalClaim:
    return PersonalClaim(
        id=str(uuid4()),
        user_id=user_id,
        request_key=str(uuid4()),
        subject_key=f"chat-insight-{index}",
        kind="preference",
        privacy_scope="personal",
        allowed_purposes=["self", "export"],
        revision=1,
        created_at=datetime.now(UTC),
    )


def _insight(
    user_id: str, run_id: str, statement: str, topic: str, created: datetime
) -> ChatInsight:
    return ChatInsight(
        id=str(uuid4()),
        user_id=user_id,
        run_id=run_id,
        identity=str(uuid4()),
        kind="preference",
        topic_key=topic,
        stance="positive",
        statement=statement,
        limitation="待核对",
        status="confirmed",
        revision=1,
        claim_id=None,
        targets=[],
        history=[],
        created_at=created,
    )


async def _message(db, session_id: str, occurred: datetime, text: str) -> ChatArchiveMessage:
    row = ChatArchiveMessage(
        id=str(uuid4()),
        session_id=session_id,
        source_key=str(uuid4()),
        sender="self",
        sender_name="本人",
        occurred_at=occurred,
        text=text,
        kind="text",
        stable_id=True,
        content_hash=str(uuid4()),
        forgotten=False,
    )
    db.add(row)
    await db.flush()
    return row


async def test_review_snapshot_finds_period_insight_beyond_recent_48(session_factory):
    async with session_factory() as db:
        session = ChatArchiveSession(
            id=str(uuid4()),
            user_id=OWNER,
            account="s8",
            source_key=str(uuid4()),
            title="旧周期",
            kind="direct",
            platform="wechat",
            participants={"self": "本人"},
            self_sender="self",
            revision=1,
        )
        db.add(session)
        await db.flush()
        old_message = await _message(
            db, session.id, datetime(2026, 6, 20, 1, tzinfo=UTC), "旧周期偏好"
        )
        target_claim = _claim(OWNER, 0)
        db.add(target_claim)
        target = _insight(
            OWNER, str(uuid4()), "旧周期偏好", "topic-old", datetime(2026, 6, 20, 2, tzinfo=UTC)
        )
        target.claim_id = target_claim.id
        db.add(target)
        db.add(ChatInsightCitation(insight_id=target.id, message_id=old_message.id, start=0, end=4))
        for index in range(49):
            message = await _message(
                db,
                session.id,
                datetime(2027, 1, 1, tzinfo=UTC) + timedelta(minutes=index),
                f"新认知{index}",
            )
            claim = _claim(OWNER, index + 1)
            db.add(claim)
            row = _insight(
                OWNER,
                str(uuid4()),
                f"新认知{index}",
                f"topic-{index}",
                datetime(2027, 1, 2, tzinfo=UTC) + timedelta(minutes=index),
            )
            row.claim_id = claim.id
            db.add(row)
            db.add(ChatInsightCitation(insight_id=row.id, message_id=message.id, start=0, end=2))
        await db.commit()
        from app.services.intelligence import migration

        await migration.migrate_chat_insights(db, OWNER, limit=100)
        found = await personal_reflection._chat_insight_snapshot(
            db, OWNER, date(2026, 6, 15), date(2026, 6, 21), "Asia/Shanghai"
        )
        assert [item["statement"] for item in found] == ["旧周期偏好"]


async def test_partial_evidence_loss_marks_needs_revalidation(session_factory):
    async with session_factory() as db:
        session = ChatArchiveSession(
            id=str(uuid4()),
            user_id=OWNER,
            account="s8",
            source_key=str(uuid4()),
            title="部分撤回",
            kind="direct",
            platform="wechat",
            participants={"self": "本人"},
            self_sender="self",
            revision=1,
        )
        db.add(session)
        await db.flush()
        first = await _message(db, session.id, datetime(2026, 6, 20, 1, tzinfo=UTC), "支持一")
        second = await _message(db, session.id, datetime(2026, 6, 20, 2, tzinfo=UTC), "支持二")
        claim = _claim(OWNER, 100)
        db.add(claim)
        insight = _insight(
            OWNER, str(uuid4()), "支持一", "topic-partial", datetime(2026, 6, 20, 3, tzinfo=UTC)
        )
        insight.claim_id = claim.id
        db.add(insight)
        await db.flush()
        db.add(ChatInsightCitation(insight_id=insight.id, message_id=first.id, start=0, end=3))
        db.add(ChatInsightCitation(insight_id=insight.id, message_id=second.id, start=0, end=3))
        await db.commit()
        await chat_analysis.withdraw_evidence(db, OWNER, [first.id])
        await db.commit()
        await db.refresh(insight)
        assert insight.status == "needs_revalidation"
        remaining = await db.scalar(
            __import__("sqlalchemy")
            .select(__import__("sqlalchemy").func.count())
            .where(ChatInsightCitation.insight_id == insight.id)
        )
        assert remaining == 1


async def test_synthesis_requires_two_independent_messages(session_factory):
    from app.services import chat_insight_synthesis as synthesis

    async with session_factory() as db:
        session = ChatArchiveSession(
            id=str(uuid4()),
            user_id=OWNER,
            account="s8",
            source_key=str(uuid4()),
            title="综合",
            kind="direct",
            platform="wechat",
            participants={"self": "本人"},
            self_sender="self",
            revision=1,
        )
        db.add(session)
        await db.flush()
        topic = "topic-synthesis"
        for index in range(2):
            message = await _message(
                db, session.id, datetime(2026, 6, 20, 9 + index, tzinfo=UTC), f"先看整体结构{index}"
            )
            insight = _insight(
                OWNER,
                str(uuid4()),
                f"先看整体结构{index}",
                topic,
                datetime(2026, 6, 20, 12, tzinfo=UTC),
            )
            db.add(insight)
            await db.flush()
            db.add(
                ChatInsightCitation(
                    insight_id=insight.id,
                    message_id=message.id,
                    start=0,
                    end=len(message.text),
                )
            )
        await db.commit()
        # F9: finish the owner's legacy migration before publishing new
        # cognition under the unified kernel.
        from app.services.intelligence import migration

        await migration.run_upgrade(db, OWNER)
        await db.commit()
        result = await synthesis.synthesize_topic(db, OWNER, topic)
        assert result["status"] == "created"
        assert result["level"] == "observation"
        assert result["evidence_count"] == 2
        again = await synthesis.synthesize_topic(db, OWNER, topic)
        assert again["status"] == "reused"
        page = await synthesis.synthesize_page(db, OWNER, 0, 20)
        assert any(item["id"] == result["id"] and item["statement"] for item in page["items"])
