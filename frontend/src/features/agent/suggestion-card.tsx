import { useState, type ReactNode } from "react"
import { parseISO } from "date-fns"
import { CheckIcon, FlagIcon, PlayIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { dayLabel } from "@/lib/dates"
import { priorityMeta } from "@/lib/priority"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { useCreateTag, useTags } from "@/features/tags/api"
import { useCreateTask, useTasks, useUpdateTask } from "@/features/tasks/api"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { Task } from "@/lib/api/types"
import type { TriageResult } from "@/features/agent/api"

const VERDICTS: Record<TriageResult["verdict"], { label: string; className: string }> = {
  actionable: { label: "可以直接做", className: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" },
  needs_decision: { label: "需要你决策", className: "bg-amber-500/15 text-amber-600 dark:text-amber-400" },
  needs_info: { label: "信息不足", className: "bg-blue-500/15 text-blue-600 dark:text-blue-400" },
  merge_or_drop: { label: "建议合并或放弃", className: "bg-muted text-muted-foreground" },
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

function ApplyButton({ applied, onClick, disabled }: { applied: boolean; onClick: () => void; disabled?: boolean }) {
  return applied ? (
    <span className="flex shrink-0 items-center gap-0.5 pt-0.5 text-xs text-muted-foreground">
      <CheckIcon className="size-3" />
      已采纳
    </span>
  ) : (
    <Button variant="outline" size="xs" className="shrink-0" disabled={disabled} onClick={onClick}>
      采纳
    </Button>
  )
}

type Props = {
  task: Task
  result: TriageResult
  onReanalyze: () => void
  /** Set while the analysis awaits a decision: offers handing the task to the agent. */
  onExecute?: () => void
  busy?: boolean
}

export function SuggestionCard({ task, result, onReanalyze, onExecute, busy }: Props) {
  const updateTask = useUpdateTask()
  const createTask = useCreateTask()
  const createTag = useCreateTag()
  const { data: tags = [] } = useTags()
  const { data: listTasks = [] } = useTasks({ kind: "list", listId: task.list_id }, "all")
  const [, select] = useSelectedTask()
  const [picked, setPicked] = useState<Set<number>>(() => new Set(result.subtasks.map((_, i) => i)))
  const [working, setWorking] = useState(false)

  const verdict = VERDICTS[result.verdict]
  const existingSubtasks = new Set(listTasks.filter((t) => t.parent_id === task.id).map((t) => t.title))
  const newSubtasks = result.subtasks.filter((s) => !existingSubtasks.has(s))
  const tagIdsByName = new Map(tags.map((t) => [t.name, t.id]))

  const priorityApplied = task.priority === result.priority
  const dueApplied = !result.suggested_due || (task.is_all_day && task.due_date === result.suggested_due)
  const tagsApplied = result.tags.every((name) => {
    const id = tagIdsByName.get(name)
    return !!id && task.tag_ids.includes(id)
  })
  const subtasksApplied = newSubtasks.length === 0

  const applyPriority = () => updateTask.mutateAsync({ id: task.id, body: { priority: result.priority } })
  const applyDue = () =>
    result.suggested_due
      ? updateTask.mutateAsync({
          id: task.id,
          body: { is_all_day: true, due_date: result.suggested_due, start_date: null, start_at: null, due_at: null },
        })
      : Promise.resolve()
  const applyTags = async () => {
    const ids = [...task.tag_ids]
    for (const name of result.tags) {
      const id = tagIdsByName.get(name) ?? (await createTag.mutateAsync({ name })).id
      if (!ids.includes(id)) ids.push(id)
    }
    await updateTask.mutateAsync({ id: task.id, body: { tag_ids: ids } })
  }
  const applySubtasks = async () => {
    for (const [i, title] of result.subtasks.entries()) {
      if (picked.has(i) && !existingSubtasks.has(title)) await createTask.mutateAsync({ title, parent_id: task.id })
    }
  }
  const run = async (fn: () => Promise<unknown>) => {
    setWorking(true)
    try {
      await fn()
    } finally {
      setWorking(false)
    }
  }
  const applyAll = () =>
    run(async () => {
      if (!priorityApplied) await applyPriority()
      if (!dueApplied) await applyDue()
      if (!tagsApplied) await applyTags()
      if (!subtasksApplied) await applySubtasks()
    })
  const finish = () => updateTask.mutate({ id: task.id, body: { agent_state: null, assignee: "me" } })

  const pm = priorityMeta(result.priority)
  const disabled = working || busy

  return (
    <div className="grid grid-cols-1 gap-3 rounded-lg border p-3">
      <div className="grid gap-1.5">
        <div className="flex items-center gap-2">
          <Badge className={cn("border-0", verdict.className)}>{verdict.label}</Badge>
        </div>
        <p className="text-sm font-medium">{result.summary}</p>
        {result.notes && <p className="text-xs leading-relaxed text-muted-foreground">{result.notes}</p>}
      </div>

      <Row label="优先级" action={<ApplyButton applied={priorityApplied} disabled={disabled} onClick={() => run(applyPriority)} />}>
        <span className={cn("flex items-center gap-1", pm.className.split(" ")[0])}>
          <FlagIcon className={cn("size-3.5", result.priority > 0 && "fill-current")} />
          {pm.label}
        </span>
      </Row>
      {result.suggested_due && (
        <Row label="截止" action={<ApplyButton applied={dueApplied} disabled={disabled} onClick={() => run(applyDue)} />}>
          {dayLabel(parseISO(result.suggested_due))}（{result.suggested_due}）
        </Row>
      )}
      {result.tags.length > 0 && (
        <Row label="标签" action={<ApplyButton applied={tagsApplied} disabled={disabled} onClick={() => run(applyTags)} />}>
          <div className="flex flex-wrap gap-1">
            {result.tags.map((name) => (
              <span key={name} className="rounded-md bg-muted px-1.5 py-0.5 text-xs">
                {name}
                {!tagIdsByName.has(name) && <span className="text-muted-foreground">（新）</span>}
              </span>
            ))}
          </div>
        </Row>
      )}
      {result.subtasks.length > 0 && (
        <Row
          label="子任务"
          action={<ApplyButton applied={subtasksApplied} disabled={disabled || picked.size === 0} onClick={() => run(applySubtasks)} />}
        >
          <div className="grid gap-1">
            {result.subtasks.map((title, i) => {
              const exists = existingSubtasks.has(title)
              return (
                <label key={i} className={cn("flex items-start gap-2 text-sm", exists && "text-muted-foreground")}>
                  <Checkbox
                    className="mt-0.5"
                    checked={exists || picked.has(i)}
                    disabled={exists}
                    onCheckedChange={(on) =>
                      setPicked((prev) => {
                        const next = new Set(prev)
                        if (on) next.add(i)
                        else next.delete(i)
                        return next
                      })
                    }
                  />
                  {title}
                </label>
              )
            })}
          </div>
        </Row>
      )}
      {result.duplicates.length > 0 && (
        <Row label="相关任务">
          <ul className="grid gap-1">
            {result.duplicates.map((d) => (
              <li key={d.task_id} className="text-sm">
                <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => select(d.task_id)}>
                  {d.title}
                </button>
                <span className="text-xs text-muted-foreground"> — {d.reason}</span>
              </li>
            ))}
          </ul>
        </Row>
      )}
      {result.agent_can_do.length > 0 && (
        <Row label="Agent 可做">
          <ul className="grid list-disc gap-0.5 pl-4 text-sm">
            {result.agent_can_do.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </Row>
      )}
      {result.questions.length > 0 && (
        <Row label="需要你答">
          <ul className="grid list-disc gap-0.5 pl-4 text-sm">
            {result.questions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </Row>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t pt-3">
        <Button size="sm" disabled={disabled || (priorityApplied && dueApplied && tagsApplied && subtasksApplied)} onClick={applyAll}>
          全部采纳
        </Button>
        {onExecute && (
          <>
            <Button size="sm" variant="outline" disabled={disabled} onClick={onExecute}>
              <PlayIcon />
              让 Agent 执行
            </Button>
            <Button size="sm" variant="ghost" disabled={disabled} onClick={finish}>
              我自己来
            </Button>
          </>
        )}
        <Button size="sm" variant="ghost" className="ml-auto" disabled={disabled} onClick={onReanalyze}>
          重新分析
        </Button>
      </div>
    </div>
  )
}
