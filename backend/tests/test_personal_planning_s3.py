import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.llm.provider import DemoProvider
from app.models.learning import LearningProgress
from app.schemas.personal_planning import PlanRevisions
from app.services import personal_planning as planning

WEEK = date(2026, 12, 7)
GOALS = "/api/v1/personal/goals"
DECISIONS = "/api/v1/personal/decisions"
PLANS = "/api/v1/personal/plans"


@pytest.fixture
def private_desktop(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("AUTH_MODE", "required")
        env.setenv("DESKTOP_USER_ID", "planning-owner")
        env.setenv("AUTH_TOKEN_PEPPER", "synthetic-s3-planning-pepper")
        env.setenv("AUTH_REGISTRATION_SECRET", "fixture-only")
        env.setenv("AUTH_REGISTRATION_ENABLED", "true")
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


async def register(client, user_id):
    result = await client.post(
        "/api/v1/auth/register",
        json={"user_id": user_id, "name": "S3 test owner"},
        headers={"X-Registration-Secret": "fixture-only"},
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}


def key():
    return str(uuid.uuid4())


async def new_goal(client, headers, title, priority=1):
    response = await client.post(GOALS, headers=headers, json={
        "request_key": key(), "title": title, "domain": "personal",
        "priority": priority, "success_criteria": "完成可展示成果",
        "target_date": (WEEK + timedelta(days=30)).isoformat(), "status": "active",
    })
    assert response.status_code == 201, response.text
    return response.json()


async def capacity(client, headers, minutes):
    response = await client.put(
        f"/api/v1/personal/weeks/{WEEK}/capacity", headers=headers,
        json={"revision": 0, "time_zone": "Asia/Shanghai",
              "capacity_minutes": minutes, "goal": "本周兼顾两个目标"},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def draft(client, headers, goals, actions, ledger_revision, capacity_revision, replaces=None):
    response = await client.post(PLANS, headers=headers, json={
        "request_key": key(), "week_start": WEEK.isoformat(),
        "goal_ids": [item["id"] for item in goals],
        "actions": actions,
        "revisions": {
            "capacity_revision": capacity_revision,
            "ledger_revision": ledger_revision,
            "goal_revisions": {item["id"]: item["revision"] for item in goals},
        },
        "replaces": replaces or [],
    })
    assert response.status_code == 201, response.text
    return response.json()


def action(title, minutes, goal_ids, action_id=None):
    return {
        "id": action_id, "title": title, "goal_ids": goal_ids,
        "planned_minutes": minutes, "depends_on": [], "origin": "manual",
    }


async def activate(client, headers, plan, ledger_revision, capacity_revision, replaces=None):
    return await client.post(f"{PLANS}/{plan['id']}/activate", headers=headers, json={
        "plan_id": plan["id"], "revision": plan["revision"],
        "revisions": {
            "capacity_revision": capacity_revision,
            "ledger_revision": ledger_revision,
            "goal_revisions": {
                goal_id: plan["input_revision_set"]["goal_revisions"][goal_id]
                for goal_id in plan["goal_ids"]
            },
        },
        "replaces": replaces or [],
    })


async def test_goals_decisions_owner_and_versions(client, private_desktop):
    owner = await register(client, "planning-owner")
    other = await register(client, "another-owner")
    first = await new_goal(client, owner, "完成作品集")
    assert first["status"] == "active"
    assert (await client.get(GOALS, headers=other)).json() == []

    same = await client.post(GOALS, headers=owner, json={
        "request_key": key(), "title": "完成作品集", "domain": "personal",
        "priority": 1, "success_criteria": "完成可展示成果",
        "target_date": (WEEK + timedelta(days=30)).isoformat(), "status": "active",
    })
    assert same.status_code == 201
    assert same.json()["id"] != first["id"]

    changed = await client.patch(f"{GOALS}/{first['id']}", headers=owner, json={
        "revision": first["revision"], "priority": 5,
    })
    assert changed.status_code == 200 and changed.json()["revision"] == 2
    stale = await client.patch(f"{GOALS}/{first['id']}", headers=owner, json={
        "revision": first["revision"], "priority": 3,
    })
    assert stale.status_code == 409
    assert (await client.patch(f"{GOALS}/{first['id']}", headers=other, json={
        "revision": 2, "priority": 3,
    })).status_code == 404

    decision = await client.post(DECISIONS, headers=owner, json={
        "request_key": key(), "question": "先做哪一项？",
        "options": ["作品集", "认证考试"], "criteria": ["截止日期"],
        "assumptions": "每周可自主支配 12 小时",
    })
    assert decision.status_code == 201, decision.text
    saved = decision.json()
    assert saved["selected_option"] is None
    chosen = await client.post(f"{DECISIONS}/{saved['id']}/choice", headers=owner, json={
        "revision": saved["revision"], "selected_option": "作品集", "rationale": "截止更近",
    })
    assert chosen.status_code == 200 and chosen.json()["decided_at"]
    assert (await client.post(f"{DECISIONS}/{saved['id']}/choice", headers=owner, json={
        "revision": saved["revision"], "selected_option": "认证考试", "rationale": "换主意",
    })).status_code == 409
    assert (await client.post(f"{DECISIONS}/{saved['id']}/choice", headers=owner, json={
        "revision": chosen.json()["revision"], "selected_option": "不存在", "rationale": "",
    })).status_code == 409


async def test_shared_weekly_ledger_conflict_and_history(client, private_desktop):
    owner = await register(client, "planning-owner")
    week = await capacity(client, owner, 720)
    cap_rev = week["revision"]
    first = await new_goal(client, owner, "完成作品集", 1)
    second = await new_goal(client, owner, "准备认证考试", 2)

    plan = await draft(client, owner, [first, second], [
        action("作品集实践", 480, [first["id"]]),
        action("共享阅读", 180, [first["id"], second["id"]]),
    ], 0, cap_rev)
    assert plan["feasibility"] == "feasible"
    assert plan["available_minutes"] == 60

    activated = await activate(client, owner, plan, 0, cap_rev)
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"
    assert activated.json()["ledger_revision"] == 1

    competing = await draft(client, owner, [second], [
        action("模拟测试", 180, [second["id"]]),
    ], 1, cap_rev)
    blocked = await activate(client, owner, competing, 1, cap_rev)
    assert blocked.status_code == 409 and "超过容量" in blocked.json()["detail"]

    progress_key = key()
    progress = await client.post(f"{PLANS}/{plan['id']}/progress", headers=owner, json={
        "plan_id": plan["id"], "revision": plan["revision"],
        "request_key": progress_key, "action_id": plan["actions"][0]["id"],
        "occurred_on": WEEK.isoformat(), "actual_minutes": 180,
        "outcome": "完成初稿", "completed": False,
        "revisions": {"capacity_revision": cap_rev, "ledger_revision": 1, "goal_revisions": {}},
    })
    assert progress.status_code == 200, progress.text
    view = progress.json()
    assert view["spent_minutes"] == 180
    assert view["reserved_minutes"] == 480
    assert view["available_minutes"] == 60

    repeat = await client.post(f"{PLANS}/{plan['id']}/progress", headers=owner, json={
        "plan_id": plan["id"], "revision": view["revision"],
        "request_key": progress_key, "action_id": plan["actions"][0]["id"],
        "occurred_on": WEEK.isoformat(), "actual_minutes": 180,
        "outcome": "完成初稿", "completed": False,
        "revisions": {"capacity_revision": cap_rev, "ledger_revision": 2, "goal_revisions": {}},
    })
    assert repeat.status_code == 200 and repeat.json()["spent_minutes"] == 180

    overrun = await client.post(f"{PLANS}/{plan['id']}/progress", headers=owner, json={
        "plan_id": plan["id"], "revision": view["revision"],
        "request_key": key(), "action_id": plan["actions"][1]["id"],
        "occurred_on": (WEEK + timedelta(days=1)).isoformat(), "actual_minutes": 600,
        "outcome": "真实超时", "completed": True,
        "revisions": {"capacity_revision": cap_rev, "ledger_revision": 2, "goal_revisions": {}},
    })
    assert overrun.status_code == 200, overrun.text
    assert overrun.json()["spent_minutes"] == 780
    assert overrun.json()["needs_replan"] is True

    history = (await client.get(PLANS, headers=owner, params={"week": WEEK.isoformat()})).json()
    assert len(history) >= 2
    assert {item["status"] for item in history} >= {"active", "draft"}


async def test_ledger_summary_includes_active_plans(client, private_desktop):
    owner = await register(client, "planning-owner")
    week = await capacity(client, owner, 100)
    cap_rev = week["revision"]
    goal = await new_goal(client, owner, "共享账本摘要")
    first = await draft(client, owner, [goal], [
        action("第一份计划", 60, [goal["id"]]),
    ], 0, cap_rev)
    assert (await activate(client, owner, first, 0, cap_rev)).status_code == 200
    second = await draft(client, owner, [goal], [
        action("第二份计划", 60, [goal["id"]]),
    ], 1, cap_rev)
    assert (await activate(client, owner, second, 1, cap_rev)).status_code == 409

    summary = (await client.get(
        f"{PLANS}/ledger/{WEEK.isoformat()}", headers=owner
    )).json()
    assert summary["plan_count"] == 1
    assert summary["reserved_minutes"] == 60
    assert summary["spent_minutes"] == 0
    assert summary["available_minutes"] == 40
    assert summary["needs_replan"] is False

    progress = await client.post(f"{PLANS}/{first['id']}/progress", headers=owner, json={
        "plan_id": first["id"], "revision": first["revision"],
        "request_key": key(), "action_id": first["actions"][0]["id"],
        "occurred_on": WEEK.isoformat(), "actual_minutes": 30,
        "outcome": "完成一半", "completed": False,
        "revisions": {"capacity_revision": cap_rev, "ledger_revision": 1, "goal_revisions": {}},
    })
    assert progress.status_code == 200, progress.text
    updated = (await client.get(
        f"{PLANS}/ledger/{WEEK.isoformat()}", headers=owner
    )).json()
    assert updated["reserved_minutes"] == 30
    assert updated["spent_minutes"] == 30
    assert updated["available_minutes"] == 40
    assert updated["revision"] == 2


async def test_stale_versions_and_cycle_rejected(client, private_desktop):
    owner = await register(client, "planning-owner")
    week = await capacity(client, owner, 480)
    goal = await new_goal(client, owner, "单一目标")
    stale_goal = dict(goal)
    updated = await client.patch(f"{GOALS}/{goal['id']}", headers=owner, json={
        "revision": goal["revision"], "priority": 4,
    })
    assert updated.status_code == 200
    stale = await draft(client, owner, [stale_goal], [
        action("单次行动", 120, [goal["id"]]),
    ], 0, week["revision"])
    assert stale["feasibility"] == "infeasible"
    assert "已更新" in " ".join(stale["conflicts"])

    first_id, second_id = str(uuid.uuid4()), str(uuid.uuid4())
    cyclic = await draft(client, owner, [updated.json()], [
        {**action("第一步", 120, [goal["id"]], first_id), "depends_on": [second_id]},
        {**action("第二步", 120, [goal["id"]], second_id), "depends_on": [first_id]},
    ], 0, week["revision"])
    assert "行动依赖存在环" in " ".join(cyclic["conflicts"])

    duplicate = await client.post(PLANS, headers=owner, json={
        "request_key": "11111111-1111-4111-8111-111111111111",
        "week_start": WEEK.isoformat(), "goal_ids": [goal["id"]],
        "actions": [action("首次计划", 60, [goal["id"]])],
        "revisions": {"capacity_revision": week["revision"], "ledger_revision": 0,
                      "goal_revisions": {goal["id"]: updated.json()["revision"]}},
    })
    assert duplicate.status_code == 201
    conflict = await client.post(PLANS, headers=owner, json={
        "request_key": "11111111-1111-4111-8111-111111111111",
        "week_start": WEEK.isoformat(), "goal_ids": [goal["id"]],
        "actions": [action("不同内容", 60, [goal["id"]])],
        "revisions": {"capacity_revision": week["revision"], "ledger_revision": 0,
                      "goal_revision": {}},
    })
    assert conflict.status_code == 422 or conflict.status_code == 409


async def test_career_learning_adoption_keeps_history_display_only(session_factory):
    async with session_factory() as db:
        owner = "planning-owner"
        db.add(LearningProgress(
            id=str(uuid.uuid4()), user_id=owner, plan_id="career-plan-1", skill="Python",
            stage=1, status="已完成", actual_hours=8, note="历史学习记录",
        ))
        await db.commit()
        learning = (await db.scalars(
            select(LearningProgress).where(LearningProgress.user_id == owner)
        )).one()
        goal = await planning.create_goal(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "title": "学习 Python", "domain": "career",
            "priority": 1, "success_criteria": "完成项目", "target_date": None,
            "status": "active",
        })())
        await db.commit()
        plan = await planning.save_draft(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "week_start": WEEK, "goal_ids": [goal.id],
            "actions": [],
            "revisions": PlanRevisions(capacity_revision=0, ledger_revision=0,
                                       goal_revisions={goal.id: goal.revision}),
            "replaces": [],
        })())
        await db.commit()
        adopted = await planning.adopt_career_learning(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "plan_id": plan.id, "revision": plan.revision,
            "learning_id": learning.id, "goal_id": goal.id, "title": "Python 实践",
            "planned_minutes": 120, "week_start": WEEK,
            "revisions": PlanRevisions(capacity_revision=0, ledger_revision=0,
                                       goal_revisions={goal.id: goal.revision}),
        })())
        await db.commit()
        assert adopted.actions[0].origin == "career_learning"
        assert adopted.actions[0].planned_minutes == 120
        assert adopted.actions[0].actual_minutes == 0
        assert Decimal(str(learning.actual_hours)) == Decimal(8)


class _CandidateProvider(DemoProvider):
    diagnostics = {"provider": "fixture", "model": "decision-v1"}

    def __init__(self, selected: str):
        self.selected = selected

    async def generate_json(self, *, system_prompt, user_prompt, schema, operation="generation"):
        assert operation == "personal.decision_candidate"
        assert "不要" in system_prompt
        return {"selected_option": self.selected, "rationale": "按你给出的标准更合适"}


async def test_model_candidate_is_not_saved_without_explicit_choice(
    client, private_desktop, monkeypatch,
):
    owner = await register(client, "planning-owner")
    created = await client.post(DECISIONS, headers=owner, json={
        "request_key": key(), "question": "先做哪一项？",
        "options": ["作品集", "认证考试"], "criteria": ["截止日期"],
        "assumptions": "每周 12 小时",
    })
    assert created.status_code == 201
    decision = created.json()
    monkeypatch.setattr(planning, "get_llm_provider", lambda role: _CandidateProvider("认证考试"))

    proposal = await client.post(
        f"{DECISIONS}/{decision['id']}/candidate", headers=owner,
    )
    assert proposal.status_code == 200, proposal.text
    candidate = proposal.json()
    assert candidate["selected_option"] == "认证考试"
    assert candidate["provider"] == "fixture"
    assert candidate["fallback"] is False

    stored = (await client.get(DECISIONS, headers=owner)).json()
    assert stored[0]["selected_option"] is None
    assert stored[0]["revision"] == decision["revision"]

    chosen = await client.post(f"{DECISIONS}/{decision['id']}/choice", headers=owner, json={
        "revision": decision["revision"], "selected_option": candidate["selected_option"],
        "rationale": candidate["rationale"],
    })
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["decided_at"]

    after = await client.post(f"{DECISIONS}/{decision['id']}/candidate", headers=owner)
    assert after.status_code == 409


async def test_model_candidate_falls_back_without_writing(client, private_desktop, monkeypatch):

    owner = await register(client, "planning-owner")
    created = await client.post(DECISIONS, headers=owner, json={
        "request_key": key(), "question": "先做哪一项？",
        "options": ["作品集", "认证考试"], "criteria": [], "assumptions": "",
    })
    assert created.status_code == 201
    decision = created.json()
    monkeypatch.setattr(planning, "get_llm_provider", lambda role: DemoProvider())

    proposal = await client.post(
        f"{DECISIONS}/{decision['id']}/candidate", headers=owner,
    )
    assert proposal.status_code == 200, proposal.text
    candidate = proposal.json()
    # B35/R43：模型不可用时不得把列表第一项包装成可靠推荐。
    assert candidate["selected_option"] is None
    assert candidate["fallback"] is True
    assert candidate["provider"] == "demo"
    assert (await client.get(DECISIONS, headers=owner)).json()[0]["selected_option"] is None


async def test_career_learning_activation_uses_one_shared_ledger(session_factory):
    from app.schemas.personal_week import WeekCapacity
    from app.services import personal_week as weeks

    owner = "planning-owner"
    async with session_factory() as db:
        week = await weeks.set_capacity(db, owner, WEEK, WeekCapacity(
            revision=0, time_zone="Asia/Shanghai", capacity_minutes=480,
            goal="本周学习 Python",
        ))
        goal = await planning.create_goal(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "title": "学习 Python", "domain": "career",
            "priority": 1, "success_criteria": "完成项目", "target_date": None,
            "status": "active",
        })())
        learning = LearningProgress(
            user_id=owner, plan_id="analysis-1", skill="Python", stage=1,
        )
        db.add(learning)
        await db.flush()
        await db.commit()

        revisions = PlanRevisions(
            capacity_revision=week.revision, ledger_revision=0,
            goal_revisions={goal.id: goal.revision},
        )
        first = await planning.activate_career_learning(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "learning_id": learning.id, "goal_id": goal.id,
            "title": "Python 实践", "planned_minutes": 120, "week_start": WEEK,
            "revisions": revisions, "plan_id": None, "plan_revision": None,
        })())
        assert first.status == "active"
        assert first.actions[0].origin == "career_learning"
        assert first.ledger_revision == 1
        assert first.reserved_minutes == 120

        second = await planning.activate_career_learning(db, owner, type("Data", (), {
            "request_key": uuid.uuid4(), "learning_id": learning.id, "goal_id": goal.id,
            "title": "Python 实践", "planned_minutes": 120, "week_start": WEEK,
            "revisions": PlanRevisions(
                capacity_revision=week.revision, ledger_revision=1,
                goal_revisions={goal.id: goal.revision},
            ),
            "plan_id": None, "plan_revision": None,
        })())
        assert second.id == first.id
        assert second.ledger_revision == 1
        await db.commit()

        with pytest.raises(planning.PlanConflict):
            await planning.activate_career_learning(db, owner, type("Data", (), {
                "request_key": uuid.uuid4(), "learning_id": learning.id, "goal_id": goal.id,
                "title": "Python 进阶", "planned_minutes": 180, "week_start": WEEK,
                "revisions": PlanRevisions(
                    capacity_revision=week.revision, ledger_revision=1,
                    goal_revisions={goal.id: goal.revision},
                ),
                "plan_id": None, "plan_revision": None,
            })())
        summary = await planning.week_ledger_summary(db, owner, WEEK)
        assert summary["revision"] == 1
        assert summary["plan_count"] == 1
        assert summary["reserved_minutes"] == 120


async def test_agent_activation_is_gated_by_approval(session_factory):
    from app.runtime.agent import tools

    args = {
        "learning_id": "learning-1", "goal_id": "goal-1", "title": "Python 实践",
        "planned_minutes": 120, "week_start": WEEK.isoformat(),
        "revisions": {
            "capacity_revision": 0, "ledger_revision": 0, "goal_revisions": {"goal-1": 1},
        },
    }
    assert "activate_career_learning" in tools.write_tools()
    async with session_factory() as db:
        with pytest.raises(tools.ToolRejected) as exc:
            await tools.invoke(
                db, user_id="planning-owner", name="activate_career_learning",
                args=args, run_id="run-1", invocation_id="call-1",
            )
    assert exc.value.code == "approval_required"
