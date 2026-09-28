"""Instructions, prompt template and output schema for agent runs.

Kept apart from the runner so the wording can be tuned without touching plumbing.
"""

from datetime import datetime

PRIORITY_LABELS = {0: "无", 1: "低", 3: "中", 5: "高"}

TRIAGE_INSTRUCTIONS = """\
你是用户的个人助理，负责「分析和筛选」用户派给你的待办事项。这次只做分析：不执行任务，不修改任何数据。

工作步骤：
1. 弄清这件事到底要什么，用一句话复述（summary）。
2. 用 todo 工具 search_tasks 查找相关或重复的已有任务，换 2~3 个关键词搜；需要细节时用 get_task。\
只有真正重复或高度相关的才放进 duplicates，并说明理由。不要调用 create_task、update_task。
3. 给出结论 verdict：
   - actionable：清楚，可以直接开始做
   - needs_decision：需要用户先做选择或取舍
   - needs_info：信息不足，没法开始
   - merge_or_drop：和已有任务重复，或者不值得做
4. 优先级 priority：5 高、3 中、1 低、0 无。综合截止时间、影响和紧迫程度判断，不要一律给高。
5. suggested_due：有明确或隐含的期限时给出 YYYY-MM-DD；已有截止日期且合理就沿用；没有依据就填 null。
6. tags：优先复用已有标签，最多 3 个；确实没有合适的才建议新标签。
7. subtasks：拆成 2~6 个具体的下一步行动，每条以动词开头；一步就能做完的事返回空数组；已有的子任务不要重复。
8. agent_can_do：你能直接替用户完成的部分，比如调研、整理资料、起草文字、写代码；做不到的不要写。
9. questions：开始之前必须由用户回答的问题；没有就返回空数组。
10. notes：用 1~3 句话说明你的判断依据。

所有文字用中文，简洁具体，不要客套。
"""

_STRINGS = {"type": "array", "items": {"type": "string"}}

TRIAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "summary",
        "verdict",
        "duplicates",
        "priority",
        "suggested_due",
        "tags",
        "subtasks",
        "agent_can_do",
        "questions",
        "notes",
    ],
    "properties": {
        "summary": {"type": "string", "description": "一句话复述这件事要什么"},
        "verdict": {
            "type": "string",
            "enum": ["actionable", "needs_decision", "needs_info", "merge_or_drop"],
        },
        "duplicates": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["task_id", "title", "reason"],
                "properties": {
                    "task_id": {"type": "string"},
                    "title": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        },
        "priority": {"type": "integer", "enum": [0, 1, 3, 5]},
        "suggested_due": {"type": ["string", "null"], "description": "YYYY-MM-DD，或 null"},
        "tags": _STRINGS,
        "subtasks": _STRINGS,
        "agent_can_do": _STRINGS,
        "questions": _STRINGS,
        "notes": {"type": "string"},
    },
}


def _due_text(task) -> str:
    if task.is_all_day:
        day = task.due_date or task.start_date
        return day.isoformat() if day else "无"
    at = task.due_at or task.start_at
    return at.isoformat() if at else "无"


def triage_prompt(
    task,
    *,
    now_local: datetime,
    timezone: str,
    list_name: str,
    task_tags: list[str],
    subtasks: list[tuple[str, bool]],
    all_tags: list[str],
    all_lists: list[str],
) -> str:
    """The user message for a triage run. `subtasks` is (title, done) pairs."""
    lines = [
        f"现在是 {now_local:%Y-%m-%d %H:%M}（{timezone}）。",
        "",
        "待分析的任务：",
        f"- id：{task.id}",
        f"- 标题：{task.title}",
        f"- 所在清单：{list_name}",
        f"- 当前优先级：{PRIORITY_LABELS.get(task.priority, '无')}",
        f"- 截止：{_due_text(task)}",
        f"- 标签：{'、'.join(task_tags) or '无'}",
        "- 描述：",
        task.content.strip() or "（无）",
    ]
    if subtasks:
        lines.append("- 已有子任务：")
        lines += [f"  - [{'x' if done else ' '}] {title}" for title, done in subtasks]
    lines += [
        "",
        f"已有标签：{'、'.join(all_tags) or '无'}",
        f"已有清单：{'、'.join(all_lists) or '无'}",
    ]
    return "\n".join(lines)
