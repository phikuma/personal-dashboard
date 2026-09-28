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
    drive_root: str,
    attachments: list[str],
    subtasks: list[tuple[str, bool]],
    all_tags: list[str],
    all_lists: list[str],
) -> str:
    """The user message for a triage run. `subtasks` is (title, done) pairs."""
    lines = _task_lines(
        task,
        now_local,
        timezone,
        list_name,
        task_tags,
        subtasks,
        "待分析的任务：",
        drive_root,
        attachments,
    )
    lines += [
        "",
        f"已有标签：{'、'.join(all_tags) or '无'}",
        f"已有清单：{'、'.join(all_lists) or '无'}",
    ]
    return "\n".join(lines)


def _task_lines(
    task, now_local, timezone, list_name, task_tags, subtasks, heading, drive_root, attachments
):
    lines = [
        f"现在是 {now_local:%Y-%m-%d %H:%M}（{timezone}）。",
        "",
        heading,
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
    if attachments:
        lines.append("- 附件：")
        lines += [f"  - {path}" for path in attachments]
    lines += ["", f"云盘在 {drive_root}，你可以直接读取里面的文件（只读）。"]
    return lines


EXECUTE_INSTRUCTIONS = """\
你是用户的个人助理，这次要实际完成任务。
当前目录是你的家（git 仓库）内的任务工作区 tasks/<task-id>/，遵循仓库根目录 AGENTS.md。
把 Markdown 报告、笔记、脚本、数据等交付物放在任务工作区，使用清晰的文件名。
对未来任务有帮助的长期笔记放在家目录 memory/，可复用脚本放在 tools/。
shell 命令没有网络访问能力；调研使用网页搜索工具，在报告中引用来源 URL。
不要运行 git commit，系统会在运行前后自动保存快照。
可用 todo 工具 search_tasks、get_task 获取上下文；需要用户决定或亲自完成的事项，
用 create_task 创建 assignee 为 me 的子任务，parent_id 设为当前任务 id。
绝不尝试完成或删除任务。遇到阻碍就停下来，在 questions 说明需要用户提供的信息，不要猜测。
最终回答必须符合输出 schema；report 用中文 Markdown 说明做了什么、结论是什么、文件在哪里，
文件路径相对你的家目录。summary 简短具体，outcome 如实选 done、partial 或 blocked。
"""

EXECUTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "outcome", "report", "files", "questions", "next_steps"],
    "properties": {
        "summary": {"type": "string"},
        "outcome": {"type": "string", "enum": ["done", "partial", "blocked"]},
        "report": {"type": "string"},
        "files": _STRINGS,
        "questions": _STRINGS,
        "next_steps": _STRINGS,
    },
}


def execute_prompt(
    task,
    *,
    now_local: datetime,
    timezone: str,
    list_name: str,
    task_tags: list[str],
    drive_root: str,
    attachments: list[str],
    subtasks: list[tuple[str, bool]],
    message: str | None,
    triage: dict | None,
) -> str:
    lines = _task_lines(
        task,
        now_local,
        timezone,
        list_name,
        task_tags,
        subtasks,
        "待执行的任务：",
        drive_root,
        attachments,
    )
    if triage:
        lines += ["", "用户已审阅以下分析：", f"摘要：{triage['summary']}"]
        for key, label in (
            ("agent_can_do", "可直接完成"),
            ("questions", "待回答问题"),
            ("subtasks", "建议子任务"),
        ):
            lines.append(f"{label}：")
            lines.extend(f"- {item}" for item in triage[key])
    if message:
        lines += ["", "用户补充要求：", message]
    lines += ["", "现在开始实际完成这项任务。"]
    return "\n".join(lines)


def followup_prompt(message: str) -> str:
    return f"用户的验收反馈或追问：\n{message}\n\n请继续处理，最终回答仍须符合输出 schema。"


def scheduled_prompt(
    task,
    *,
    occurrence: str,
    now_local: datetime,
    timezone: str,
    list_name: str,
    task_tags: list[str],
    drive_root: str,
    attachments: list[str],
) -> str:
    lines = _task_lines(
        task, now_local, timezone, list_name, task_tags, [], "定时任务：", drive_root, attachments
    )
    lines += [
        "",
        f"这是重复任务在 {occurrence} 的一次运行，每次使用新的会话。",
        "先读取工作区内的 notes.md（如果存在），结束时更新它，记录下次运行需要知道的信息。",
        "现在开始执行，最终回答须符合输出 schema。",
    ]
    return "\n".join(lines)


KINDS = ["project", "system", "org", "person", "topic"]


def obj(props, required=None):
    return {
        "type": "object",
        "properties": props,
        "required": required or list(props),
        "additionalProperties": False,
    }


def arr(item):
    return {"type": "array", "items": item}


S = {"type": "string"}

EXTRACT_SCHEMA = obj(
    {
        "tasks": arr(
            obj(
                {
                    "id": S,
                    "entities": arr(obj({"name": S, "kind": {"type": "string", "enum": KINDS}})),
                }
            )
        )
    }
)

MERGE_SCHEMA = obj(
    {
        "entities": arr(
            obj({"name": S, "kind": {"type": "string", "enum": KINDS}, "aliases": arr(S)})
        ),
        "topics": arr(obj({"name": S, "description": S, "entities": arr(S)})),
    }
)

STORY_SCHEMA = obj(
    {
        "summary": S,
        "timeline": arr(obj({"date": S, "event": S})),
        "status": S,
        "open_items": arr(S),
        "unrelated": arr(obj({"id": S, "reason": S})),
    }
)

KNOWLEDGE_INSTRUCTIONS = """你在为一个个人待办系统构建「知识层」：把零散的任务按实体和主题串起来。任务大多是工作事项，也有少量个人事务。只根据给出的内容判断，不要联网，不要读写文件，直接给出结构化结果。"""

EXTRACT_PROMPT = """下面是一批任务（JSON，每行一条）。为每条任务抽取 0～5 个有意义的实体：
- project：具体的项目、产品（如某个产品、某个上线项目）
- system：系统、平台、工具、报表、接口（如 CRM、数据平台、某个内部报表）
- org：机构、公司、部门（托管行、交易所、监管机构、外部供应商）
- person：明确是人的名字或称呼
- topic：反复出现的业务主题（如季度报告、税务、审计、招聘）

规则：
- 用规范写法：同一个东西统一成最常见、最清楚的名字（例如用常用简称，而不是冗长的完整名称；英文缩写保持大写）。
- 不要泛泛的词：邮件、会议、问题、需求、测试、文件、周报这类单独出现时不算实体。
- 宁缺毋滥：拿不准的不要写。每条任务都要出现在输出里，没有实体就给空数组。

已经在别的批次里出现过的实体名（尽量复用这些写法）：
{vocab}

任务：
{tasks}"""


def topic_range(tasks: int) -> tuple[int, int]:
    """How many topics to ask for: about one per 30-60 tasks, 3 to 40."""
    return max(3, min(20, tasks // 60)), max(5, min(40, tasks // 30))


MERGE_PROMPT = """下面是从 {n} 条任务里抽出的全部实体：名称、类型、出现次数、几条示例任务标题。请做两件事：

1. 合并同义实体：同一个东西的不同写法合成一个，给出规范名称和别名列表（别名必须来自下面的名称原文）。类型以最合适的为准。只出现一次、且不重要的实体可以丢弃（不要出现在输出里）。
2. 归纳主题：主题是一条持续一段时间的工作线或生活线（例如「新系统上线」「年度审计」「搬家」），由若干规范实体定义。给出 {low}～{high} 个主题，每个一句话描述，并列出定义它的实体（用规范名称）。主题之间可以共享实体。

实体（名称｜类型｜次数｜示例）：
{entities}"""

STORY_PROMPT = """主题「{name}」：{description}
下面是按时间排列的相关任务（JSON，每行一条）。请写出这条线的来龙去脉：
- summary：3～5 句话，起因、经过、现在的状态
- timeline：5～12 个关键节点（日期 + 事件）
- status：一句话现状
- open_items：还没做完的事（来自未完成任务）
- unrelated：明显和这个主题无关、被误归进来的任务（id + 理由）；没有就空数组
- 除 unrelated 外，所有文字都用任务标题（可以简写）来指代任务，不要写任务 id。

任务：
{tasks}"""

VERIFY_PROMPT = """主题「{name}」：{description}
当前摘要：{summary}
下面是召回的候选任务。逐条核验它是否属于这条主题：
- 只有这条任务明显是这条工作线里的一步，才归入；只是都涉及同一个大类（比如都和同一个常用系统、同一类业务有关）不算。
- 拿不准或不属于，就剔除。每条任务都要出现在输出里，keep 表示留下，并用 reason 写明理由。
任务：
{tasks}"""
VERIFY_SCHEMA = obj({"tasks": arr(obj({"id": S, "keep": {"type": "boolean"}, "reason": S}))})
REPORT_SCHEMA = obj({"summary": S, "markdown": S})
REPORT_TEMPLATES = {
    "personal": "# 个人回顾\n\n## 本周做了什么\n\n## 卡在哪\n\n## 下周打算",
    "work": "# 工作周报\n\n## 按主题（项目）分组的进展\n\n## 风险与需要协调的事\n\n## 下周计划\n\n措辞正式，可直接提交。",
}
REPORT_INSTRUCTIONS = "只依据提供的数据撰写中文周报，不要调用工具或读写文件，不虚构进展。遵循模板；对照上期计划，说明已完成与未完成。"
