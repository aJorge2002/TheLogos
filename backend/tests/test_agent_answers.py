"""A turn always ends with something useful: loops, exhausted budgets, failing tools and a failing model."""

import json
import time

import anyio
import pytest

from backend.mnemosyne import Mnemosyne
from backend.nous import GenerationOptions, ModelNotFound, ProviderError, ProviderTimeout, StreamEvent, ToolCall
from backend.praxis import ApprovalBroker, Permissions, Tool, ToolError
from backend.praxis.agent import ToolRuntime, run_turn
from backend.praxis.limits import AgentLimits
from backend.tests.conftest import FakeProvider

pytestmark = pytest.mark.anyio

QUICK = {"retry_delay_s": 0}


class Habit(FakeProvider):
    """Plays ``habit(step)`` → (tool, arguments) or None for as long as tools are offered; answers otherwise."""

    def __init__(self, habit, answer="Here is what I found.", final_error=None):
        super().__init__()
        self.habit, self.answer, self.final_error, self.step = habit, answer, final_error, 0

    async def stream_chat(self, model, messages, options, tools=None):
        self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
        wanted = self.habit(self.step) if tools else None
        self.step += 1
        if wanted:
            for index, call in enumerate(wanted if isinstance(wanted, list) else [wanted]):
                yield StreamEvent("tool_call", tool_call=ToolCall(f"c{self.step}-{index}", *call))
        elif self.final_error:
            raise self.final_error
        elif self.answer:
            yield StreamEvent("content", self.answer)
        yield StreamEvent("done", stats={})


def tool(name="look", run=None, risk="read", **extra):
    ran = []

    async def default(arguments, context):
        return f"result for {json.dumps(arguments, sort_keys=True)}"

    async def counted(arguments, context):
        ran.append(arguments)
        return await (run or default)(arguments, context)

    made = Tool(
        name=name, description="A test tool", risk=risk, run=counted,
        parameters={"type": "object", "properties": {"at": {"type": "integer"}}}, **extra,
    )
    return made, ran


async def play(tmp_path, provider, tools, limits=None, permissions=None, on_approval=None, content="Look into it", ctx=None):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", content)
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    broker = ApprovalBroker(timeout_s=5)
    runtime = ToolRuntime(tools=tools, permissions=permissions or Permissions(), broker=broker)
    events = []
    async for line in run_turn(
        store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"],
        assistant=assistant, start_event={"type": "start"}, system_prompt="", max_messages=60, runtime=runtime,
        limits=limits or AgentLimits(**QUICK), ctx=ctx,
    ):
        event = json.loads(line)
        events.append(event)
        if event["type"] == "approval_required":
            (on_approval or (lambda b, a: b.resolve(a["id"], approve=False)))(broker, event["approval"])
    return store, conv["id"], events


def final(events):
    assert events[-1]["type"] == "done", events[-1]
    message = events[-1]["message"]
    assert message["status"] == "complete" and message["content"].strip()
    return message


def results(events):
    return [e["message"]["content"] for e in events if e["type"] == "tool_result"]


# --- the budget -----------------------------------------------------------------------------------


async def test_work_that_makes_progress_may_take_more_than_eight_steps(tmp_path):
    # Seen live: "read all my notes" stopped after 8 different notes with no answer at all.
    look, ran = tool()
    provider = Habit(lambda step: ("look", {"at": step}) if step < 14 else None)
    _, _, events = await play(tmp_path, provider, [look])
    assert len(ran) == 14
    assert final(events)["content"] == "Here is what I found."
    assert "stopped" not in (events[-1]["message"]["stats"] or {})


async def test_an_exhausted_budget_ends_in_an_answer_written_without_tools(tmp_path):
    look, ran = tool()
    provider = Habit(lambda step: ("look", {"at": step}))
    _, _, events = await play(tmp_path, provider, [look], AgentLimits(max_steps=3, **QUICK))
    assert len(ran) == 3 and len(provider.calls) == 4
    last = provider.calls[-1]
    assert last["tools"] is None and last["options"].think is False
    assert "3 steps" in last["messages"][-1].content  # it is told why it must answer now
    message = final(events)
    assert message["content"] == "Here is what I found." and message["stats"]["stopped"] == "steps"


async def test_the_time_budget_ends_in_an_answer_too(tmp_path):
    look, ran = tool()
    provider = Habit(lambda step: ("look", {"at": step}))
    _, _, events = await play(tmp_path, provider, [look], AgentLimits(max_seconds=0, **QUICK))
    assert len(ran) == 1
    assert final(events)["stats"]["stopped"] == "time"


async def test_the_note_to_answer_now_is_not_stored(tmp_path):
    look, _ = tool()
    store, cid, _ = await play(tmp_path, Habit(lambda s: ("look", {"at": s})), [look], AgentLimits(max_steps=1, **QUICK))
    assert [m["role"] for m in store.get_messages(cid)] == ["user", "assistant", "tool", "assistant"]


# --- when even the last answer fails ----------------------------------------------------------------


async def test_a_failed_final_answer_becomes_a_truthful_summary(tmp_path):
    async def run(arguments, context):
        if arguments["at"] == 1:
            raise ToolError("The second drawer is locked")
        return f"Drawer {arguments['at']} holds 12 spoons"

    look, _ = tool(run=run)
    provider = Habit(lambda step: ("look", {"at": step}), final_error=ProviderError("the model crashed"))
    store, cid, events = await play(tmp_path, provider, [look], AgentLimits(max_steps=3, **QUICK))
    message = final(events)
    assert events[-1]["fallback"] is True
    assert "the model crashed" in message["content"]
    assert "Drawer 0 holds 12 spoons" in message["content"] and "Drawer 2 holds 12 spoons" in message["content"]
    assert "The second drawer is locked" in message["content"]
    assert store.get_messages(cid)[-1]["content"] == message["content"]


async def test_an_empty_final_answer_becomes_a_summary_too(tmp_path):
    look, _ = tool()
    _, _, events = await play(tmp_path, Habit(lambda s: ("look", {"at": s}), answer=""), [look], AgentLimits(max_steps=2, **QUICK))
    assert 'result for {"at": 0}' in final(events)["content"]


async def test_a_tool_call_written_as_text_is_not_an_answer(tmp_path):
    look, _ = tool()
    provider = Habit(lambda s: ("look", {"at": s}), answer='<tool_call>\n{"name": "look"}\n</tool_call>')
    _, _, events = await play(tmp_path, provider, [look], AgentLimits(max_steps=2, **QUICK))
    assert "<tool_call>" not in final(events)["content"] and events[-1]["fallback"] is True


async def test_an_empty_reply_is_asked_for_once_more_without_tools(tmp_path):
    provider = FakeProvider()
    look, _ = tool()
    provider.script = [{"chunks": []}, {"chunks": ["Four."]}]
    _, _, events = await play(tmp_path, provider, [look])
    assert final(events)["content"] == "Four."
    assert provider.calls[1]["tools"] is None and len(provider.calls) == 2


async def test_an_empty_reply_twice_is_an_error_that_says_so(tmp_path):
    provider = FakeProvider()
    provider.script = [{"chunks": []}, {"chunks": []}]
    _, _, events = await play(tmp_path, provider, [])
    assert events[-1]["message"]["status"] == "error" and "without a reply" in events[-1]["message"]["error"]


async def test_a_model_failure_mid_task_is_retried_once(tmp_path):
    look, _ = tool()
    provider = FakeProvider()
    provider.script = [{"tool_calls": [ToolCall("c1", "look", {"at": 1})]}, {"error": ProviderError("runner died")}, {"chunks": ["Done."]}]
    _, _, events = await play(tmp_path, provider, [look])
    assert final(events)["content"] == "Done." and len(provider.calls) == 3


@pytest.mark.parametrize("error", [ModelNotFound("gone"), ProviderTimeout("slow")])
async def test_failures_that_would_only_repeat_are_not_retried(tmp_path, error):
    provider = FakeProvider()
    provider.script = [{"error": error}]
    _, _, events = await play(tmp_path, provider, [])
    assert events[-1]["type"] == "error" and len(provider.calls) == 1


async def test_reasoning_without_end_is_cut_short_and_answered(tmp_path):
    class Rambler(FakeProvider):
        async def stream_chat(self, model, messages, options, tools=None):
            self.calls.append({"options": options, "tools": tools})
            if options.think is False:
                yield StreamEvent("content", "42.")
            else:
                for _ in range(1000):
                    yield StreamEvent("thinking", "hmm " * 10)
            yield StreamEvent("done", stats={})

    provider = Rambler()
    _, _, events = await play(tmp_path, provider, [], AgentLimits(max_thinking_chars=400, **QUICK))
    assert final(events)["content"] == "42." and len(provider.calls) == 2
    assert sum(len(e["text"]) for e in events if e["type"] == "thinking") < 600


# --- loops ------------------------------------------------------------------------------------------


async def test_an_identical_read_is_not_run_twice_and_a_loop_ends_in_an_answer(tmp_path):
    look, ran = tool()
    store, _, events = await play(tmp_path, provider := Habit(lambda s: ("look", {"at": 1})), [look])
    assert len(ran) == 1 and len(provider.calls) == 4  # the read, two repeats, the answer
    assert "already" in results(events)[1]
    assert final(events)["stats"]["stopped"] == "no_progress"
    audit = store.list_audit()  # repeats are recorded, as not run
    assert [(a["decision"], a["status"]) for a in audit] == [("allowed", "skipped"), ("allowed", "skipped"), ("allowed", "ok")]


async def test_argument_order_does_not_hide_a_repeat(tmp_path):
    look, ran = tool()
    look.parameters["properties"]["b"] = {"type": "integer"}
    calls = [("look", {"at": 1, "b": 2}), ("look", {"b": 2, "at": 1})]
    await play(tmp_path, Habit(lambda s: calls[s] if s < 2 else None), [look])
    assert len(ran) == 1


async def test_reads_run_again_after_something_changed(tmp_path):
    look, ran = tool()
    change, _ = tool("change", risk="write")
    calls = [("look", {"at": 1}), ("change", {}), ("look", {"at": 1})]
    await play(
        tmp_path, Habit(lambda s: calls[s] if s < 3 else None), [look, change],
        permissions=Permissions(tool_modes={"change": "allow"}),
    )
    assert len(ran) == 2


async def test_polling_something_that_does_not_change_is_no_progress(tmp_path):
    async def same(arguments, context):
        return "still working"

    status, ran = tool("status", run=same, volatile=True)
    _, _, events = await play(tmp_path, Habit(lambda s: ("status", {})), [status])
    assert len(ran) == 3  # it does run each time: it could have changed
    assert final(events)["stats"]["stopped"] == "no_progress"


async def test_a_call_that_cannot_work_is_not_repeated(tmp_path):
    async def missing(arguments, context):
        raise ToolError("No such file")

    look, ran = tool(run=missing)
    _, _, events = await play(tmp_path, Habit(lambda s: ("look", {"at": 1})), [look])
    assert len(ran) == 1
    assert "No such file" in results(events)[1] and "already failed" in results(events)[1]
    final(events)


async def test_an_unexpected_failure_gets_one_more_try(tmp_path):
    attempts = []

    async def flaky(arguments, context):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("busy")
        return "worked"

    look, _ = tool(run=flaky)
    _, _, events = await play(tmp_path, Habit(lambda s: ("look", {"at": 1}) if s < 2 else None), [look])
    assert results(events)[1] == "worked"


async def test_a_tool_that_is_broken_is_given_up_on(tmp_path):
    # Seen live: seven different pictures asked of an image engine that could not make any.
    async def broken(arguments, context):
        raise OSError("the engine is gone")

    look, ran = tool(run=broken, risk="create")
    provider = Habit(lambda s: [("look", {"at": n}) for n in range(6)] if s == 0 else None)
    _, _, events = await play(tmp_path, provider, [look])
    assert len(ran) == 3
    assert "keeps failing" in results(events)[-1]


async def test_failure_after_failure_ends_in_an_answer(tmp_path):
    async def broken(arguments, context):
        raise ToolError(f"Drawer {arguments['at']} is stuck")

    look, ran = tool(run=broken)
    _, _, events = await play(tmp_path, Habit(lambda s: ("look", {"at": s})), [look])
    assert len(ran) == 4
    assert final(events)["stats"]["stopped"] == "no_progress"


async def test_a_denied_action_is_not_asked_for_again(tmp_path):
    change, ran = tool("change", risk="write")
    asked = []

    def deny(broker, approval):
        asked.append(approval)
        broker.resolve(approval["id"], approve=False)

    _, _, events = await play(tmp_path, Habit(lambda s: ("change", {"at": 1})), [change], on_approval=deny)
    assert len(asked) == 1 and ran == []
    assert "was not run" in results(events)[1]
    final(events)


async def test_repeated_changes_still_go_through_approval(tmp_path):
    # Only reads are reused: doing something twice is the owner's decision, each time.
    change, ran = tool("change", risk="write")
    asked = []

    def allow(broker, approval):
        asked.append(approval)
        broker.resolve(approval["id"], approve=True)

    await play(tmp_path, Habit(lambda s: ("change", {"at": 1}) if s < 2 else None), [change], on_approval=allow)
    assert len(asked) == 2 and len(ran) == 2


# --- running tools -----------------------------------------------------------------------------------


async def test_independent_reads_run_side_by_side_in_order(tmp_path):
    async def slow(arguments, context):
        await anyio.sleep(0.2)
        return f"drawer {arguments['at']}"

    look, _ = tool(run=slow)
    provider = Habit(lambda s: [("look", {"at": n}) for n in range(5)] if s == 0 else None)
    started = time.monotonic()
    store, _, events = await play(tmp_path, provider, [look])
    assert time.monotonic() - started < 0.8
    assert results(events) == [f"drawer {n}" for n in range(5)]
    assert [a["arguments"]["at"] for a in reversed(store.list_audit())] == list(range(5))


async def test_changes_never_run_side_by_side(tmp_path):
    running, most = [], []

    async def slow(arguments, context):
        running.append(1)
        most.append(len(running))
        await anyio.sleep(0.02)
        running.pop()
        return f"done {arguments['at']}"

    change, _ = tool("change", run=slow, risk="write")
    provider = Habit(lambda s: [("change", {"at": n}) for n in range(3)] if s == 0 else None)
    await play(tmp_path, provider, [change], permissions=Permissions(tool_modes={"change": "allow"}))
    assert max(most) == 1


async def test_stopping_during_side_by_side_reads_is_audited(tmp_path):
    async def endless(arguments, context):
        await anyio.sleep(30)

    look, _ = tool(run=endless)
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Look")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    provider = Habit(lambda s: [("look", {"at": n}) for n in range(2)])
    started = time.monotonic()
    with anyio.move_on_after(0.3):
        async for _ in run_turn(
            store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"], assistant=assistant,
            start_event={"type": "start"}, system_prompt="", max_messages=60, limits=AgentLimits(**QUICK),
            runtime=ToolRuntime(tools=[look], permissions=Permissions(), broker=ApprovalBroker()),
        ):
            pass
    assert time.monotonic() - started < 2
    assert [a["error"] for a in store.list_audit()] == ["cancelled while running"] * 2


async def test_reads_that_finished_before_a_stop_are_audited_as_run(tmp_path):
    async def mixed(arguments, context):
        await anyio.sleep(30 if arguments["at"] else 0)
        return "read"

    look, _ = tool(run=mixed)
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Look")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    provider = Habit(lambda s: [("look", {"at": n}) for n in range(2)])
    with anyio.move_on_after(0.3):
        async for _ in run_turn(
            store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"], assistant=assistant,
            start_event={"type": "start"}, system_prompt="", max_messages=60, limits=AgentLimits(**QUICK),
            runtime=ToolRuntime(tools=[look], permissions=Permissions(), broker=ApprovalBroker()),
        ):
            pass
    assert {a["arguments"]["at"]: a["status"] for a in store.list_audit()} == {0: "ok", 1: "error"}


async def test_code_tools_get_the_minute_they_are_promised():
    from backend.praxis import default_tools
    from backend.praxis.execution import TIMEOUT_S

    for name in ("run_python", "run_command"):
        found = next(t for t in default_tools() if t.name == name)
        assert found.timeout_s > TIMEOUT_S  # its own limit reports the output so far; the loop's would lose it


# --- the prompt stays the same from step to step ------------------------------------------------------


async def test_each_step_only_adds_to_the_prompt(tmp_path):
    # A changed beginning makes Ollama read everything again: about 20 s per step on the owner's laptop.
    async def long(arguments, context):
        return f"note {arguments['at']} " + "word " * 600

    look, _ = tool(run=long)
    provider = Habit(lambda s: ("look", {"at": s}) if s < 6 else None)
    await play(tmp_path, provider, [look], ctx=32768)
    prompts = [c["messages"] for c in provider.calls]
    assert len(prompts) == 7
    for before, after in zip(prompts, prompts[1:]):
        assert after[: len(before)] == before


async def test_every_result_of_a_step_reaches_the_model_whole(tmp_path):
    # All but the last used to be cut to 1,200 characters before the model had seen them, so it read them again.
    async def long(arguments, context):
        return f"note {arguments['at']} " + "word " * 500 + "END"

    look, _ = tool(run=long)
    provider = Habit(lambda s: [("look", {"at": n}) for n in range(3)] if s == 0 else None)
    await play(tmp_path, provider, [look], ctx=16384)
    seen = [m.content for m in provider.calls[1]["messages"] if m.role == "tool"]
    assert len(seen) == 3 and all(text.endswith("END") for text in seen)
