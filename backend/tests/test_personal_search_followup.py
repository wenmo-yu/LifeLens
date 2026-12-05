"""Search the full owned record history before applying projection and pagination."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import insert
from test_integrated_remediation import concurrent_sessions  # noqa: F401

from app.models.personal_record import PersonalRecord, PersonalRecordVersion
from app.runtime.agent.personal_tools import search_personal_sources


async def test_search_finds_old_full_text_in_both_databases(concurrent_sessions):  # noqa: F811
    owner = "long-history-owner"
    start = datetime(2023, 1, 1, tzinfo=UTC)
    boundaries = {"since": "2010-01-01", "until": "2010-12-31", "source_types": ["record"]}
    ids = [str(uuid4()) for _ in range(606)]
    async with concurrent_sessions.begin() as db:
        await db.execute(insert(PersonalRecord), [
            {"id": identifier, "user_id": owner if index < 605 else "other",
             "request_key": str(uuid4()), "revision": 1,
             "recorded_at": start + timedelta(days=index)}
            for index, identifier in enumerate(ids)
        ])
        await db.execute(insert(PersonalRecordVersion), [
            {"record_id": identifier, "revision": 1,
             "body": "甲" * 700 + "旧项目 A_100%" if index in {0, 1, 605} else "近期记录",
             "event_date": date(2010, 1, 1) if index in {0, 1, 605} else None}
            for index, identifier in enumerate(ids)
        ])
        searched = await search_personal_sources(db, owner, {
            "query": "a_100%", **boundaries, "limit": 1,
        }, None)
        assert searched["total"] == 2
        assert str(searched["items"][0]["id"]) == ids[1]
        assert "旧项目 A_100%" in searched["items"][0]["source_excerpt"]
        following = await search_personal_sources(db, owner, {
            "query": "a_100%", **boundaries, "limit": 1, "offset": 1,
        }, None)
        assert [str(item["id"]) for item in following["items"]] == [ids[0]]
        assert (await search_personal_sources(db, owner, {
            "query": "a_100_", **boundaries,
        }, None))["total"] == 0
