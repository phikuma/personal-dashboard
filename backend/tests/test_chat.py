import asyncio
import json

from app.models import AgentRun, Conversation
from app.runner.codex_adapter import TurnOutcome
from app.runner.main import Runner
from app.runner.prompts import CHAT_INSTRUCTIONS
from tests.test_runner import FakeAdapter


def finish(factory, run_id, text="好的"):
    with factory() as db:
        run = db.get(AgentRun, run_id)
        run.status, run.result = "succeeded", {"text": text, "actions": []}
        db.commit()


def test_conversation_api(api, client, factory, config):
    first = api.post("/conversations", message="  帮我看看明天有什么安排\n第二行  ")
    assert first["title"] == "帮我看看明天有什么安排" and first["busy"]
    [turn] = first["turns"]
    assert (turn["kind"], turn["status"]) == ("chat", "queued")
    assert turn["message"] == "帮我看看明天有什么安排\n第二行"
    assert turn["task_id"] is None and turn["conversation_id"] == first["id"]
    path = f"/api/v1/conversations/{first['id']}/messages"
    assert client.post(path, json={"message": "再问一句"}).status_code == 409
    for body in ({"message": " "}, {}):
        assert client.post(path, json=body).status_code == 422
    finish(factory, turn["id"])
    second = api.post(f"/conversations/{first['id']}/messages", message="再问一句")
    assert [t["message"] for t in second["turns"]] == [turn["message"], "再问一句"]
    other = api.post("/conversations", message="x" * 60)
    assert other["title"] == "x" * 39 + "…"
    assert [c["id"] for c in api.get("/conversations")] == [other["id"], first["id"]]
    assert api.patch(f"/conversations/{first['id']}", title="安排")["title"] == "安排"

    runs = config.data_dir / "runs"
    runs.mkdir()
    for t in second["turns"]:
        (runs / f"{t['id']}.jsonl").write_text("{}\n")
    api.delete(f"/conversations/{first['id']}")
    assert not list(runs.iterdir())
    with factory() as db:
        assert db.get(AgentRun, turn["id"]) is None
    assert client.get(f"/api/v1/conversations/{first['id']}").status_code == 404
    # Chat runs stay out of agent runs on tasks and out of the review.
    assert api.get("/agent/runs", task_id="none") == []


def test_conversation_about_a_task(api, client):
    task = api.task("准备季度汇报")
    chat = api.post("/conversations", message="这件事怎么拆？", task_id=task["id"])
    assert chat["task_id"] == task["id"]
    hidden = api.post("/lists", name="私事", knowledge_scope="excluded")
    secret = api.task("秘密", list_id=hidden["id"])
    response = client.post("/api/v1/conversations", json={"message": "x", "task_id": secret["id"]})
    assert response.status_code == 404
    api.delete(f"/tasks/{task['id']}")
    api.delete("/trash")
    assert api.get(f"/conversations/{chat['id']}")["task_id"] is None


class ChatAdapter(FakeAdapter):
    def __init__(self, text="已经建好了。"):
        super().__init__(TurnOutcome("thread-chat", "completed", text))
        self.items = []

    async def run_turn(self, **kwargs):
        self.calls.append(kwargs)
        emit = kwargs["on_event"]
        emit({"ts": "now", "method": "item/agentMessage/delta", "payload": {"delta": "已经"}})
        emit({"ts": "now", "method": "item/reasoning/textDelta", "payload": {"delta": "…"}})
        for item in self.items:
            emit({"ts": "now", "method": "item/completed", "payload": {"item": item}})
        return self.outcome


def tool_call(tool, task=None, error=None, server="todo"):
    content = [{"type": "text", "text": json.dumps(task, ensure_ascii=False)}] if task else []
    return {
        "type": "mcpToolCall",
        "server": server,
        "tool": tool,
        "arguments": {},
        "result": {"content": content} if task else None,
        "error": {"message": error} if error else None,
    }


def test_chat_turns(api, factory, config):
    task = api.task("准备季度汇报", content="要给领导看")
    chat = api.post("/conversations", message="帮我拆一下", task_id=task["id"])
    adapter = ChatAdapter()
    adapter.items = [
        tool_call("search_tasks", {"id": "x", "title": "y"}),
        tool_call("create_task", {"id": "new-id", "title": "整理数据"}),
        tool_call("update_task", error="任务不存在"),
        tool_call("create_task", {"id": "other"}, server="other"),
    ]

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.tick()
        assert list(runner.chats) == [chat["turns"][0]["id"]] and not runner.active
        await asyncio.gather(*runner.chats.values())
        finished = api.get(f"/conversations/{chat['id']}")
        assert not finished["busy"]
        [turn] = finished["turns"]
        assert turn["status"] == "succeeded"
        assert turn["result"] == {
            "text": "已经建好了。",
            "actions": [
                {"tool": "create_task", "task_id": "new-id", "title": "整理数据", "error": None},
                {"tool": "update_task", "task_id": None, "title": None, "error": "任务不存在"},
            ],
        }
        assert "准备季度汇报" in turn["prompt"] and "要给领导看" in turn["prompt"]
        assert turn["prompt"].endswith("帮我拆一下") and "现在是" in turn["prompt"]
        call = adapter.calls[0]
        assert call["thread_id"] is None and call["schema"] is None
        assert call["cwd"] == config.data_dir / "agent" / "chat"
        assert call["instructions"] == CHAT_INSTRUCTIONS.format(
            drive_root=(config.data_dir / "drive").resolve()
        )
        log = (config.data_dir / "runs" / f"{turn['id']}.jsonl").read_text().splitlines()
        methods = [json.loads(line)["method"] for line in log]
        assert "item/agentMessage/delta" in methods
        assert "item/reasoning/textDelta" not in methods
        with factory() as db:
            assert db.get(Conversation, chat["id"]).thread_id == "thread-chat"

        adapter.items = []
        second = api.post(f"/conversations/{chat['id']}/messages", message="第二个问题")
        await runner.tick()
        await asyncio.gather(*runner.chats.values())
        call = adapter.calls[1]
        assert call["thread_id"] == "thread-chat"
        assert "准备季度汇报" not in call["prompt"] and call["prompt"].endswith("第二个问题")
        assert "用户：帮我拆一下\n你：已经建好了。" in call["restart_prompt"]
        assert api.get(f"/conversations/{chat['id']}")["turns"][1]["status"] == "succeeded"
        assert second["busy"]
        await runner.close()

    asyncio.run(scenario())


def test_chat_has_its_own_slots(api, factory, config):
    refine = api.post(f"/tasks/{api.task()['id']}/agent/refine")
    api.post(f"/tasks/{api.task()['id']}/agent/refine")
    chats = [api.post("/conversations", message=str(i)) for i in range(3)]
    adapter = FakeAdapter()
    adapter.wait_cancel = True

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.tick()
        assert list(runner.active) == [refine["id"]]
        assert list(runner.chats) == [c["turns"][0]["id"] for c in chats[:2]]
        await runner.close()

    asyncio.run(scenario())


def test_failed_chat_keeps_what_it_did(api, factory, config):
    chat = api.post("/conversations", message="建个任务")
    adapter = ChatAdapter()
    adapter.outcome = TurnOutcome("thread-chat", "failed", "", error="模型出错")
    adapter.items = [tool_call("create_task", {"id": "t", "title": "新任务"})]

    async def scenario():
        runner = Runner(factory, config, adapter)
        await runner.start()
        await runner.execute(runner.claim(chat=True))
        [turn] = api.get(f"/conversations/{chat['id']}")["turns"]
        assert (turn["status"], turn["error"]) == ("failed", "模型出错")
        assert turn["result"]["actions"][0]["task_id"] == "t"

        empty = api.post(f"/conversations/{chat['id']}/messages", message="再来")
        adapter.outcome, adapter.items = TurnOutcome("thread-chat", "completed", "  "), []
        await runner.execute(runner.claim(chat=True))
        turn = api.get(f"/conversations/{chat['id']}")["turns"][1]
        assert turn["id"] == empty["turns"][1]["id"]
        assert (turn["status"], turn["error"], turn["result"]) == ("failed", "没有回复", None)
        await runner.close()

    asyncio.run(scenario())
