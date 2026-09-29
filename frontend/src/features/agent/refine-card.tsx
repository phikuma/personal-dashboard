import { useState, type ReactNode } from "react"
import { format, parseISO } from "date-fns"
import { toast } from "sonner"
import { FlagIcon, SendIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { dayLabel } from "@/lib/dates"
import { priorityMeta } from "@/lib/priority"
import { Button } from "@/components/ui/button"
import { useCreateTag, useTags } from "@/features/tags/api"
import { useDeleteTask, useTasks, useUpdateTask } from "@/features/tasks/api"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { Task } from "@/lib/api/types"
import type { RefineResult } from "@/features/agent/api"

const RELATIONS: Record<RefineResult["related"][number]["relation"], string> = {
  duplicate: "重复",
  before: "前置",
  after: "后续",
  related: "相关",
}

function Row({ label, children, action }: { label: string; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-start gap-3 text-sm">
      <span className="w-14 shrink-0 pt-0.5 text-xs text-muted-foreground">{label}</span>
      <div className="min-w-0 flex-1">{children}</div>
      {action}
    </div>
  )
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="grid gap-2">
      <span className="text-xs font-medium text-muted-foreground">{title}</span>
      {children}
    </div>
  )
}

function Priority({ value }: { value: number }) {
  const pm = priorityMeta(value)
  return (
    <span className={cn("inline-flex items-center gap-1", pm.className.split(" ")[0])}>
      <FlagIcon className={cn("size-3.5", value > 0 && "fill-current")} />
      {pm.label}
    </span>
  )
}

const dueText = (day: string) => `${dayLabel(parseISO(day))}（${day}）`

/** The task's current due day, as YYYY-MM-DD in local time. */
function currentDue(task: Task) {
  if (task.is_all_day) return task.due_date ?? task.start_date
  const at = task.due_at ?? task.start_at
  return at ? format(new Date(at), "yyyy-MM-dd") : null
}

/** Result of a refine run: what the agent filled in (undoable) and what it only suggests. */
type Props = {
  task: Task
  result: RefineResult
  busy?: boolean
  /** Opens the hand-over dialog; the card offers it when the agent suggests handing over. */
  onHandOff?: () => void
}

export function RefineCard({ task, result, busy, onHandOff }: Props) {
  const updateTask = useUpdateTask()
  const deleteTask = useDeleteTask()
  const createTag = useCreateTag()
  const { data: tags = [] } = useTags()
  const { data: listTasks = [] } = useTasks({ kind: "list", listId: task.list_id }, "all")
  const [, select] = useSelectedTask()
  const [working, setWorking] = useState(false)
  const [undone, setUndone] = useState<Set<string>>(() => new Set())
  const { applied } = result

  const tagName = new Map(tags.map((t) => [t.id, t.name]))
  const tagId = new Map(tags.map((t) => [t.name, t.id]))
  const children = listTasks.filter((t) => t.parent_id === task.id)
  // Ones you've already ticked off stay.
  const addedSubtasks = children.filter((t) => applied.subtask_ids.includes(t.id) && t.status === "open")
  const block = applied.content_block
  const due = currentDue(task)

  const update = (body: Parameters<typeof updateTask.mutateAsync>[0]["body"]) =>
    updateTask.mutateAsync({ id: task.id, body })
  const run = async (fn: () => Promise<unknown>) => {
    setWorking(true)
    try {
      await fn()
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setWorking(false)
    }
  }

  // Filled in by the agent; undo only while the field still holds what it wrote.
  const filled = [
    applied.priority != null && {
      key: "priority",
      label: "优先级",
      value: <Priority value={applied.priority} />,
      live: task.priority === applied.priority,
      undo: () => update({ priority: 0 }),
    },
    applied.due_date && {
      key: "due",
      label: "截止",
      value: dueText(applied.due_date),
      live: task.is_all_day && task.due_date === applied.due_date,
      undo: () => update({ due_date: null }),
    },
    applied.tag_ids.length > 0 && {
      key: "tags",
      label: "标签",
      value: applied.tag_ids.map((id) => tagName.get(id) ?? "已删除").join("、"),
      live: applied.tag_ids.some((id) => task.tag_ids.includes(id)),
      undo: () => update({ tag_ids: task.tag_ids.filter((id) => !applied.tag_ids.includes(id)) }),
    },
    applied.subtask_ids.length > 0 && {
      key: "subtasks",
      label: "子任务",
      value: `${applied.subtask_ids.length} 条`,
      live: addedSubtasks.length > 0,
      undo: async () => {
        for (const t of addedSubtasks) await deleteTask.mutateAsync(t.id)
      },
    },
    block && {
      key: "content",
      label: "描述",
      value: [result.details.trim() && "补充了背景", result.related.length && `列出 ${result.related.length} 条相关任务`]
        .filter(Boolean)
        .join("，"),
      live: task.content.includes(block),
      undo: () => update({ content: task.content.replace(block, "").trimEnd() }),
    },
  ].filter((row) => !!row)

  // The user had already set these; the agent's differing opinion needs a click.
  const newTags = result.tags.filter((name) => {
    const id = tagId.get(name)
    return !id || (!task.tag_ids.includes(id) && !applied.tag_ids.includes(id))
  })
  const suggested = [
    applied.priority == null &&
      result.priority > 0 &&
      task.priority !== result.priority && {
        key: "priority",
        label: "优先级",
        value: (
          <span className="inline-flex items-center gap-1">
            <Priority value={task.priority} /> → <Priority value={result.priority} />
          </span>
        ),
        apply: () => update({ priority: result.priority }),
      },
    applied.due_date == null &&
      result.due &&
      due !== result.due && {
        key: "due",
        label: "截止",
        value: `${due ? `${dueText(due)} → ` : ""}${dueText(result.due)}`,
        apply: () =>
          update({ is_all_day: true, due_date: result.due, start_date: null, start_at: null, due_at: null }),
      },
    newTags.length > 0 && {
      key: "tags",
      label: "标签",
      value: newTags.map((name) => (tagId.has(name) ? name : `${name}（新）`)).join("、"),
      apply: async () => {
        const ids = [...task.tag_ids]
        for (const name of newTags) ids.push(tagId.get(name) ?? (await createTag.mutateAsync({ name })).id)
        await update({ tag_ids: ids })
      },
    },
  ].filter((row) => !!row)

  const disabled = working || busy

  return (
    <div className="grid grid-cols-1 gap-4 rounded-lg border p-3">
      <div className="grid gap-1">
        <p className="text-sm font-medium">{result.summary}</p>
        {result.notes && <p className="text-xs leading-relaxed text-muted-foreground">{result.notes}</p>}
      </div>

      {filled.length > 0 && (
        <Group title="已补充">
          {filled.map((row) => (
            <Row
              key={row.key}
              label={row.label}
              action={
                row.live ? (
                  <Button
                    variant="ghost"
                    size="xs"
                    className="shrink-0"
                    disabled={disabled}
                    onClick={() => run(async () => {
                      await row.undo()
                      setUndone((prev) => new Set(prev).add(row.key))
                    })}
                  >
                    撤销
                  </Button>
                ) : (
                  <span className="shrink-0 pt-0.5 text-xs text-muted-foreground">{undone.has(row.key) ? "已撤销" : "已改动"}</span>
                )
              }
            >
              <span className={cn(!row.live && "text-muted-foreground line-through")}>{row.value}</span>
            </Row>
          ))}
        </Group>
      )}

      {suggested.length > 0 && (
        <Group title="建议（点「采纳」才会改）">
          {suggested.map((row) => (
            <Row
              key={row.key}
              label={row.label}
              action={
                <Button variant="outline" size="xs" className="shrink-0" disabled={disabled} onClick={() => run(row.apply)}>
                  采纳
                </Button>
              }
            >
              {row.value}
            </Row>
          ))}
        </Group>
      )}

      {result.related.length > 0 && (
        <Group title="相关任务">
          <ul className="grid gap-1">
            {result.related.map((r) => (
              <li key={r.task_id} className="text-sm">
                <span className="mr-1.5 rounded bg-muted px-1 py-0.5 text-xs text-muted-foreground">{RELATIONS[r.relation]}</span>
                <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => select(r.task_id)}>
                  {r.title}
                </button>
                <span className="text-xs text-muted-foreground"> — {r.reason}</span>
              </li>
            ))}
          </ul>
        </Group>
      )}

      {result.handoff?.suggested && onHandOff && task.status === "open" && !task.agent_state && (
        <div className="flex items-start gap-3 rounded-md bg-muted/60 p-2.5 text-sm">
          <div className="min-w-0 flex-1">
            <span className="font-medium">适合整件交给 Agent：</span>
            {result.handoff.reason}
          </div>
          <Button size="xs" variant="outline" className="shrink-0" disabled={disabled} onClick={onHandOff}>
            <SendIcon />
            交给 Agent…
          </Button>
        </div>
      )}

      {result.questions.length > 0 && (
        <Group title="需要你回答">
          <ul className="grid list-disc gap-0.5 pl-4 text-sm">
            {result.questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </Group>
      )}

      {filled.length === 0 && suggested.length === 0 && result.related.length === 0 && result.questions.length === 0 && (
        <p className="text-sm text-muted-foreground">没有需要补充的。</p>
      )}
    </div>
  )
}
