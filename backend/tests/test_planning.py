"""Planning: proposed plans, approval, the step runner, schedules, resuming, approvals mid-plan."""

import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.nous import ProviderError, ProviderRegistry, ToolCall
from backend.praxis.planner import Plans, describe_schedule, next_run, parse_schedule, step_prompt
from backend.tests.conftest import FakeProvider, read_events

STEPS = [
    {"title": "Gather", "instruction": "List three bakeries in town."},
    {"title": "Summarise", "instruction": "Write one line about each."},
]


def wait_for(client, plan_id, statuses, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        plan = client.get(f"/api/plans/{plan_id}").json()
        if plan["status"] in statuses:
            return plan
        time.sleep(0.05)
    raise AssertionError(f"plan stayed {plan['status']}, wanted {statuses}")


def make_plan(app, schedule=None, steps=STEPS):
    return app.state.plans.create("Bakeries", "Find and describe bakeries", steps, schedule)


# --- schedules -------------------------------------------------------------------------------------


def test_schedules_are_understood_and_described():
    assert parse_schedule("") is None and parse_schedule("once") is None
    assert parse_schedule("daily 8:00") == {"every": "day", "at": "08:00"}
    assert parse_schedule("weekdays at 07:30") == {"every": "weekday", "at": "07:30"}
    assert parse_schedule("weekly monday 09:00") == {"every": "week", "day": 0, "at": "09:00"}
    assert parse_schedule("every friday 17:15") == {"every": "week", "day": 4, "at": "17:15"}
    assert parse_schedule("every 4 hours") == {"every": "hours", "n": 4}
    assert describe_schedule(parse_schedule("weekdays 07:30")) == "Weekdays at 07:30"
    for bad in ("sometimes", "daily 25:00", "every 30 hours", "blursday 08:00"):
        with pytest.raises(ValueError):
            parse_schedule(bad)


def test_next_run_times():
    friday_evening = datetime(2026, 12, 4, 18, 0).astimezone()
    assert next_run({"every": "day", "at": "08:00"}, friday_evening).strftime("%a %H:%M") == "Sat 08:00"
    assert next_run({"every": "weekday", "at": "08:00"}, friday_evening).strftime("%a %H:%M") == "Mon 08:00"
    assert next_run({"every": "week", "day": 4, "at": "19:00"}, friday_evening).strftime("%a %d %H:%M") == "Fri 04 19:00"
    assert next_run({"every": "hours", "n": 4}, friday_evening).strftime("%H:%M") == "22:00"


# --- proposing -------------------------------------------------------------------------------------


def test_the_model_proposes_and_nothing_runs_until_approved(client, provider, app):
    provider.script = [
        {"tool_calls": [ToolCall("c1", "propose_plan", {"title": "Daily briefing", "goal": "Start each day informed", "steps": STEPS, "schedule": "weekdays 07:30"})]},
        {"chunks": ["I proposed a plan; please review it."]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "Set up a daily briefing"}))
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "ok" and "Nothing runs until the user approves" in result["message"]["content"]
    [plan] = client.get("/api/plans").json()
    assert (plan["status"], plan["schedule_text"], plan["origin_conversation_id"]) == ("proposed", "Weekdays at 07:30", cid)
    assert [s["title"] for s in plan["steps"]] == ["Gather", "Summarise"] and plan["conversation_id"] is None


def test_proposals_are_checked(client, provider):
    provider.script = [
        {"tool_calls": [ToolCall("c1", "propose_plan", {"title": "x", "goal": "y", "steps": [], "schedule": "sometimes"})]},
        {"chunks": ["ok"]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "plan"}))
    assert next(e for e in events if e["type"] == "tool_result")["status"] == "error"
    assert client.get("/api/plans").json() == []


# --- running ---------------------------------------------------------------------------------------


def test_an_approved_plan_runs_step_by_step(client, provider, app):
    plan = make_plan(app)
    provider.script = [{"chunks": ["Crumb, Rise, Oven."]}, {"chunks": ["Crumb: sourdough. Rise: cakes. Oven: bread."]}]
    assert client.post(f"/api/plans/{plan['id']}/approve").json()["status"] in ("approved", "running", "done")
    done = wait_for(client, plan["id"], {"done", "failed"})
    assert done["status"] == "done" and done["runs"] == 1
    assert [s["result"] for s in done["steps"]] == ["Crumb, Rise, Oven.", "Crumb: sourdough. Rise: cakes. Oven: bread."]
    second_prompt = provider.calls[1]["messages"][-1].content
    assert "Now do step 2: Write one line about each." in second_prompt and "Crumb, Rise, Oven." in second_prompt
    assert "propose_plan" not in [t.name for t in provider.calls[0]["tools"] or []]  # a plan does not make plans
    conversation = client.get(f"/api/conversations/{done['conversation_id']}").json()
    assert conversation["title"] == "Plan: Bakeries" and len(conversation["messages"]) == 4


def test_a_failed_step_stops_the_plan(client, provider, app):
    plan = make_plan(app)
    provider.script = [{"error": ProviderError("model crashed")}, {"error": ProviderError("model crashed")}]  # and when tried again
    client.post(f"/api/plans/{plan['id']}/approve")
    failed = wait_for(client, plan["id"], {"failed", "done"})
    assert failed["status"] == "failed" and failed["error"] == "Step 1 failed"
    assert [s["status"] for s in failed["steps"]] == ["failed", "pending"]
    assert "model crashed" in failed["steps"][0]["error"]


def test_scheduled_plans_wait_for_their_time_and_repeat(client, provider, app):
    plan = make_plan(app, schedule=parse_schedule("daily 03:00"))
    approved = client.post(f"/api/plans/{plan['id']}/approve").json()
    assert approved["status"] == "approved" and approved["next_run_at"] > datetime.now(timezone.utc).isoformat()[:19]
    time.sleep(0.3)
    assert client.get(f"/api/plans/{plan['id']}").json()["runs"] == 0  # not yet
    provider.script = [{"chunks": ["one"]}, {"chunks": ["two"]}]
    client.post(f"/api/plans/{plan['id']}/run")
    deadline = time.monotonic() + 10
    while client.get(f"/api/plans/{plan['id']}").json()["runs"] < 1 or client.get(f"/api/plans/{plan['id']}").json()["status"] != "approved":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    after = client.get(f"/api/plans/{plan['id']}").json()
    assert after["next_run_at"] > datetime.now(timezone.utc).isoformat()[:19] and after["steps"][1]["result"] == "two"


def test_a_restart_resumes_mid_plan_without_repeating_finished_steps(config):
    first = create_app(config, ProviderRegistry([FakeProvider()]))
    plans: Plans = first.state.plans
    plan = plans.create("Bakeries", "Find and describe bakeries", STEPS)
    step1, step2 = plan["steps"]
    plans.set_step(step1["id"], "done", result="Crumb, Rise, Oven.")
    plans.set_step(step2["id"], "running")  # the server stopped here
    plans.set_status(plan["id"], "running")

    provider = FakeProvider()
    provider.script = [{"chunks": ["Summaries."]}]
    second = create_app(config, ProviderRegistry([provider]))
    with TestClient(second, base_url="http://127.0.0.1") as client:
        done = wait_for(client, plan["id"], {"done", "failed"})
    assert done["status"] == "done" and len(provider.calls) == 1
    assert "Crumb, Rise, Oven." in provider.calls[0]["messages"][-1].content
    assert [s["result"] for s in done["steps"]] == ["Crumb, Rise, Oven.", "Summaries."]


def test_approvals_inside_a_step_pause_the_plan_until_answered(client, provider, app):
    plan = make_plan(app, steps=[STEPS[0]])
    provider.script = [
        {"tool_calls": [ToolCall("c1", "remember", {"fact": "Ana runs Crumb"})]},
        {"chunks": ["Remembered Ana."]},
    ]
    client.post(f"/api/plans/{plan['id']}/approve")
    waiting = wait_for(client, plan["id"], {"waiting"})
    [approval] = [a for a in client.get("/api/approvals").json() if a["conversation_id"] == waiting["conversation_id"]]
    assert approval["tool"] == "remember" and approval["expires_at"] > datetime.now(timezone.utc).isoformat()[:19]
    assert client.post(f"/api/approvals/{approval['id']}", json={"approve": True}).status_code == 200
    done = wait_for(client, plan["id"], {"done", "failed"})
    assert done["status"] == "done" and client.get("/api/memories").json()[0]["text"] == "Ana runs Crumb"


def test_lifecycle_rules(client, app):
    plan = make_plan(app)
    pid = plan["id"]
    assert client.post(f"/api/plans/{pid}/run").status_code == 409  # approve first
    assert client.post(f"/api/plans/{pid}/resume").status_code == 409
    edited = client.put(f"/api/plans/{pid}", json={"title": "Bakeries v2", "goal": "g", "steps": [STEPS[0]], "schedule": "daily 08:00"}).json()
    assert (edited["title"], len(edited["steps"]), edited["schedule_text"]) == ("Bakeries v2", 1, "Every day at 08:00")
    assert client.put(f"/api/plans/{pid}", json={"title": "t", "goal": "g", "steps": [STEPS[0]], "schedule": "sometimes"}).status_code == 422
    assert client.post(f"/api/plans/{pid}/reject").json()["status"] == "rejected"
    assert client.post(f"/api/plans/{pid}/reject").status_code == 409
    assert client.delete(f"/api/plans/{pid}").status_code == 204
    assert client.get(f"/api/plans/{pid}").status_code == 404

    scheduled = make_plan(app, schedule=parse_schedule("daily 03:00"))
    client.post(f"/api/plans/{scheduled['id']}/approve")
    assert client.post(f"/api/plans/{scheduled['id']}/pause").json()["status"] == "paused"
    assert client.post(f"/api/plans/{scheduled['id']}/resume").json()["status"] == "approved"
    assert client.post(f"/api/plans/{scheduled['id']}/cancel").json()["status"] == "cancelled"


def test_incognito_chats_cannot_make_plans(client):
    session = client.post("/api/incognito").json()
    tools = read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "hi"}))[0]["tools"]
    assert "propose_plan" not in tools


def test_step_prompts_carry_the_goal_and_earlier_results():
    plan = {
        "title": "T", "goal": "G",
        "steps": [
            {"id": 1, "ordinal": 1, "title": "A", "instruction": "do a", "status": "done", "result": "found x"},
            {"id": 2, "ordinal": 2, "title": "B", "instruction": "do b", "status": "pending", "result": None},
            {"id": 3, "ordinal": 3, "title": "C", "instruction": "do c", "status": "pending", "result": None},
        ],
    }
    prompt = step_prompt(plan, plan["steps"][1])
    assert "step 2 of 3" in prompt and "Goal: G" in prompt and "found x" in prompt
    assert f"({datetime.now().date().isoformat()})" in prompt.splitlines()[0]  # models do not know the date
    assert "2. B (this step)" in prompt and "3. C (later)" in prompt and prompt.rstrip().endswith("what you found or made.")


def test_each_plan_can_use_its_own_model(client, provider, app):
    plan = make_plan(app, steps=[STEPS[0]])
    edited = client.put(
        f"/api/plans/{plan['id']}",
        json={"title": "Bakeries", "goal": "g", "steps": [STEPS[0]], "provider": "ollama", "model": "logos-reasoning:latest"},
    ).json()
    assert (edited["provider"], edited["model"]) == ("ollama", "logos-reasoning:latest")
    provider.script = [{"chunks": ["done"]}]
    client.post(f"/api/plans/{plan['id']}/approve")
    wait_for(client, plan["id"], {"done", "failed"})
    assert provider.calls[-1]["model"] == "logos-reasoning:latest"
    cleared = client.put(f"/api/plans/{plan['id']}", json={"title": "Bakeries", "goal": "g", "steps": [STEPS[0]], "model": ""}).json()
    assert cleared["model"] is None and cleared["provider"] is None
