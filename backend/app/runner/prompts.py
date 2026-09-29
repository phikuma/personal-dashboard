"""Instructions, prompt template and output schema for agent runs.

Kept apart from the runner so the wording can be tuned without touching plumbing.
"""

from datetime import datetime

PRIORITY_LABELS = {0: "无", 1: "低", 3: "中", 5: "高"}

REFINE_INSTRUCTIONS = """\
你是用户的个人助理，负责「完善」用户的一条待办：补充细节、找出关联任务、定好优先级和截止日期。\
这件事由用户自己去做，你不执行它，也不修改任何数据；系统会根据你的输出更新任务。
需要查资料时可以用网页搜索，命令也能联网（比如用 curl 读网页）；附件用 pdftotext、pandoc 或 python 读。

工作步骤：
1. 弄清这件事要什么，用一句话复述（summary）。
2. 找关联任务：用 todo 工具 search_tasks 换 2~4 个关键词搜，需要细节时用 get_task；\
也参考下面给出的相关主题和近期任务。只放确实有关的，relation 选：
   - duplicate：和这条是同一件事
   - before：要先做完它，这条才能做
   - after：这条做完之后要接着做的
   - related：同一件事的其他部分，或者做这条时值得参考的
   不要调用 create_task、update_task。
3. details：补充用户做这件事时用得上的信息，写成纯文本，不用 Markdown 标题和加粗，\
可以用「- 」开头的列表，总共不超过 300 字：
   - 背景：从关联任务、主题、附件里理出的来龙去脉
   - 要点：附件或资料里的关键信息；查了网页的，附上来源链接
   - 完成标准：做到什么程度算完成
   描述里已经写了的不要重复，也不要罗列关联任务（系统会单独列出）；没有可补充的就返回空字符串。
   描述里「—— Agent 补充」开头的那一段是上次补充的，这次会整段换成你的 details 和 related，\
仍然有用的内容要重新写进来。
4. priority：5 高、3 中、1 低、0 无。综合截止时间、影响和紧迫程度判断，不要一律给高。
5. due：有明确或隐含的期限时给出 YYYY-MM-DD；已有截止日期且合理就沿用；没有依据就填 null，不要凭空定一个日期。
6. tags：优先复用已有标签，最多 3 个；确实没有合适的才建议新标签。
7. subtasks：拆成 2~6 个具体的下一步行动，每条以动词开头；一步就能做完的事返回空数组；\
已有子任务时只补缺少的关键步骤，不要重复。
8. questions：只有用户本人知道、又会影响怎么做的问题；没有就返回空数组。
9. notes：用 1~2 句话说明优先级和截止日期的判断依据。
10. handoff：这件事适不适合整件交给 agent 去做（suggested），用一句话说明理由（reason）。\
要读写多个文件、产出报告、表格、文档或代码、需要来回改好几轮的才建议；\
需要用户本人出面、做决定或线下完成的，不建议。

所有文字用中文，简洁具体，不要客套。
"""

_STRINGS = {"type": "array", "items": {"type": "string"}}

REFINE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "summary",
        "details",
        "related",
        "priority",
        "due",
        "tags",
        "subtasks",
        "questions",
        "notes",
        "handoff",
    ],
    "properties": {
        "summary": {"type": "string", "description": "一句话复述这件事要什么"},
        "details": {"type": "string", "description": "补充到描述里的纯文本，可以为空"},
        "related": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["task_id", "relation", "reason"],
                "properties": {
                    "task_id": {"type": "string"},
                    "relation": {
                        "type": "string",
                        "enum": ["duplicate", "before", "after", "related"],
                    },
                    "reason": {"type": "string"},
                },
            },
        },
        "priority": {"type": "integer", "enum": [0, 1, 3, 5]},
        "due": {"type": ["string", "null"], "description": "YYYY-MM-DD，或 null"},
        "tags": _STRINGS,
        "subtasks": _STRINGS,
        "questions": _STRINGS,
        "notes": {"type": "string"},
        "handoff": {
            "type": "object",
            "additionalProperties": False,
            "required": ["suggested", "reason"],
            "properties": {"suggested": {"type": "boolean"}, "reason": {"type": "string"}},
        },
    },
}


def _due_text(task) -> str:
    if task.is_all_day:
        day = task.due_date or task.start_date
        return day.isoformat() if day else "无"
    at = task.due_at or task.start_at
    return at.isoformat() if at else "无"


def refine_prompt(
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
    """The user message for a refine run. `subtasks` is (title, done) pairs."""
    lines = _task_lines(
        task,
        now_local,
        timezone,
        list_name,
        task_tags,
        subtasks,
        "待完善的任务：",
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


_AGENT_RULES = """\
你是用户的个人助理，在自己的家（git 仓库）里替用户做事，遵循仓库根目录 AGENTS.md。
当前目录是任务工作区 tasks/<task-id>/：报告、笔记、脚本、数据等产出放在这里，文件名清楚；
对以后有用的长期笔记放家目录 memory/，可复用脚本放 tools/。
命令可以联网；调研优先用网页搜索，引用来源 URL。读 PDF、Word、Excel、PPT 用 pdftotext、pandoc 或 python。
不要运行 git commit，系统会在运行前后自动保存快照。
可用 todo 工具 search_tasks、get_task 了解上下文；需要用户决定或亲自做的事，
用 create_task 建 assignee 为 me 的子任务，parent_id 设为当前任务 id。
绝不尝试完成或删除任务。遇到阻碍就停下来，说明需要用户提供什么，不要猜测。
"""

# Hand-over threads live on in the Codex client, so they reply like a normal conversation.
HANDOFF_INSTRUCTIONS = (
    _AGENT_RULES
    + """\
回复用中文 Markdown，像正常对话一样：第一行用一句话说结果（它也是发给用户的通知），
然后按需要说明做了什么、结论、文件在哪里；需要用户回答的问题单独列出来。
"""
)

SCHEDULED_INSTRUCTIONS = (
    _AGENT_RULES
    + """\
最终回答必须符合输出 schema：report 用中文 Markdown 说明做了什么、结论是什么、文件在哪里，
文件路径相对你的家目录；summary 简短具体；outcome 如实选 done、partial 或 blocked；
需要用户回答的放进 questions。
"""
)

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


def handoff_markdown(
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
) -> str:
    """HANDOFF.md: what a task handed to the agent is about, for the runner's first turn and
    for anyone who opens the project in the Codex client later (§9.10)."""
    lines = [f"# 交接：{task.title}", ""]
    lines += _task_lines(
        task,
        now_local,
        timezone,
        list_name,
        task_tags,
        subtasks,
        "任务：",
        drive_root,
        attachments,
    )
    if message:
        lines += ["", "## 用户补充要求", "", message]
    lines += [
        "",
        "## 怎么做",
        "",
        "- 这件事由你整件完成：调研、起草、产出文件。用户可能在 Codex 客户端里打开这个项目，接着和你对话。",
        "- 进度、做过的决定和下一步写在当前目录的 NOTES.md，换一段对话也能接上。",
        "- 需要用户决定或亲自做的事，用 todo 工具 create_task 建 assignee 为 me 的子任务，"
        f"parent_id 为 {task.id}。",
        f'- 交付物定稿后调用 todo 工具 deliver(task_id="{task.id}", files=[...], summary="...")：'
        "文件会复制进云盘、挂到任务上，用户在待办里验收。没做完就不要调用。",
    ]
    return "\n".join(lines)


def execute_prompt(handoff: str) -> str:
    return (
        "用户把下面这件事整件交给了你。当前目录是它的 Codex 项目，说明也保存在 HANDOFF.md：\n\n"
        f"{handoff}\n\n现在开始做。"
    )


def followup_prompt(message: str) -> str:
    return f"用户的验收反馈或追问：\n{message}\n\n请继续处理。"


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
