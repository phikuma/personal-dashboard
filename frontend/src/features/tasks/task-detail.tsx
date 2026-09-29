import { useEffect, useRef, useState } from "react"
import { format } from "date-fns"
import { useNavigate } from "react-router"
import { toast } from "sonner"
import {
  ArrowUpLeftIcon,
  BotIcon,
  InboxIcon,
  ListIcon,
  MoreHorizontalIcon,
  RepeatIcon,
  RotateCcwIcon,
  SendIcon,
  TimerIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react"

import { TaskCheckbox } from "@/components/task/task-checkbox"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { AgentPanel, AgentRefineButton } from "@/features/agent/agent-panel"
import { HandoffDialog } from "@/features/agent/handoff-dialog"
import { Attachments } from "@/features/drive/attachments"
import { useFocusActions, useFocusStats } from "@/features/focus/api"
import { formatDuration } from "@/features/focus/use-focus-clock"
import { useLists } from "@/features/lists/api"
import { useCompletions, useDeleteTask, useMoveTask, useRestoreTask, useTask, useUpdateTask } from "@/features/tasks/api"
import { DatePicker } from "@/features/tasks/date-picker"
import { PriorityMenu } from "@/features/tasks/priority-menu"
import { Subtasks } from "@/features/tasks/subtasks"
import { TagPicker } from "@/features/tasks/tag-picker"
import { TaskTopics } from "@/features/knowledge/task-topics"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { Task, TaskUpdate } from "@/lib/api/types"

/** Textarea that grows with its content and saves on blur (and Enter, for single-line fields). */
function AutoField({
  value,
  onSave,
  placeholder,
  className,
  singleLine,
  disabled,
}: {
  value: string
  onSave: (value: string) => void
  placeholder: string
  className?: string
  singleLine?: boolean
  disabled?: boolean
}) {
  const [draft, setDraft] = useState(value)
  const ref = useRef<HTMLTextAreaElement>(null)

  useEffect(() => setDraft(value), [value])
  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = "auto"
    el.style.height = `${el.scrollHeight}px`
  }, [draft])

  const commit = () => {
    const next = singleLine ? draft.replace(/\n/g, " ").trim() : draft
    if (singleLine && !next) return setDraft(value)
    if (next !== value) onSave(next)
  }

  return (
    <textarea
      ref={ref}
      rows={1}
      value={draft}
      disabled={disabled}
      placeholder={placeholder}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (singleLine && e.key === "Enter") {
          e.preventDefault()
          e.currentTarget.blur()
        }
      }}
      className={
        "w-full resize-none overflow-hidden bg-transparent outline-none placeholder:text-muted-foreground " +
        (className ?? "")
      }
    />
  )
}

function DetailBody({ task }: { task: Task }) {
  const [, select] = useSelectedTask()
  const { data: lists = [] } = useLists()
  const updateTask = useUpdateTask()
  const moveTask = useMoveTask()
  const deleteTask = useDeleteTask()
  const restoreTask = useRestoreTask()
  const { start: startFocus } = useFocusActions()
  const { data: focus } = useFocusStats(task.id)
  const { data: completions = [] } = useCompletions(task.id, !!task.repeat_rule)
  const navigate = useNavigate()
  const trashed = !!task.deleted_at
  const update = (body: TaskUpdate) => updateTask.mutate({ id: task.id, body })
  const list = lists.find((l) => l.id === task.list_id)
  const [handingOff, setHandingOff] = useState(false)

  return (
    <div className="flex h-full flex-col">
      <HandoffDialog task={task} open={handingOff} onOpenChange={setHandingOff} />
      <div className="flex h-12 shrink-0 items-center gap-1 border-b px-3">
        <TaskCheckbox
          className="mx-1"
          checked={task.status !== "open"}
          priority={task.priority}
          onCheckedChange={(checked) => !trashed && update({ status: checked ? "done" : "open" })}
        />
        <DatePicker task={task} onChange={update} disabled={trashed} />
        <div className="ml-auto flex items-center">
          <AgentRefineButton task={task} />
          <PriorityMenu value={task.priority} onChange={(priority) => update({ priority })} disabled={trashed} />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" aria-label="更多">
                <MoreHorizontalIcon />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {trashed ? (
                <DropdownMenuItem onSelect={() => restoreTask.mutate(task.id)}>
                  <RotateCcwIcon />
                  恢复
                </DropdownMenuItem>
              ) : (
                <>
                  <DropdownMenuItem
                    disabled={task.status !== "open"}
                    onSelect={() =>
                      startFocus.mutate(
                        { mode: "pomodoro", task_id: task.id },
                        { onSuccess: () => navigate("/focus"), onError: (err) => toast.error(err.message) },
                      )
                    }
                  >
                    <TimerIcon />
                    开始专注
                  </DropdownMenuItem>
                  {!task.repeat_rule && task.status === "open" && !trashed && (
                    <DropdownMenuItem disabled={task.agent_state === "executing"} onSelect={() => setHandingOff(true)}>
                      <SendIcon />
                      交给 Agent…
                    </DropdownMenuItem>
                  )}
                  {task.repeat_rule && (
                    <DropdownMenuItem
                      onSelect={() => update({ assignee: task.assignee === "agent" ? "me" : "agent" })}
                    >
                      <BotIcon />
                      {task.assignee === "agent" ? "改为自己做" : "交给 Agent 定时执行"}
                    </DropdownMenuItem>
                  )}
                  {!task.parent_id && (
                    <DropdownMenuSub>
                      <DropdownMenuSubTrigger>
                        <ListIcon />
                        移动到
                      </DropdownMenuSubTrigger>
                      <DropdownMenuSubContent>
                        {lists.map((l) => (
                          <DropdownMenuItem
                            key={l.id}
                            disabled={l.id === task.list_id}
                            onSelect={() => moveTask.mutate({ id: task.id, body: { list_id: l.id, section_id: null } })}
                          >
                            {l.is_inbox ? <InboxIcon /> : <ListIcon style={l.color ? { color: l.color } : undefined} />}
                            {l.is_inbox ? "收集箱" : l.name}
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuSubContent>
                    </DropdownMenuSub>
                  )}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    variant="destructive"
                    onSelect={() => {
                      deleteTask.mutate(task.id)
                      select(null)
                    }}
                  >
                    <Trash2Icon />
                    删除
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
          <Button variant="ghost" size="icon-sm" aria-label="关闭" onClick={() => select(null)}>
            <XIcon />
          </Button>
        </div>
      </div>

      {trashed && (
        <div className="flex items-center justify-between gap-2 border-b bg-muted/60 px-4 py-2 text-sm text-muted-foreground">
          这个任务在回收站里
          <Button size="xs" variant="outline" onClick={() => restoreTask.mutate(task.id)}>
            恢复
          </Button>
        </div>
      )}

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {task.parent_id && (
          <button
            type="button"
            onClick={() => select(task.parent_id)}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <ArrowUpLeftIcon className="size-3.5" />
            返回父任务
          </button>
        )}
        <AutoField
          singleLine
          value={task.title}
          disabled={trashed}
          placeholder="标题"
          onSave={(title) => update({ title })}
          className="text-lg font-semibold"
        />
        <AutoField
          value={task.content}
          disabled={trashed}
          placeholder="描述"
          onSave={(content) => update({ content })}
          className="min-h-16 text-sm leading-relaxed"
        />
        <AgentPanel task={task} />
        <Subtasks parent={task} disabled={trashed} />
        <Attachments task={task} disabled={trashed} />
        <TagPicker value={task.tag_ids} onChange={(tag_ids) => update({ tag_ids })} disabled={trashed} />
        <TaskTopics taskId={task.id} />
      </div>

      <div className="flex h-10 shrink-0 items-center justify-between border-t px-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          {list?.is_inbox ? <InboxIcon className="size-3.5" /> : <ListIcon className="size-3.5" />}
          {list ? (list.is_inbox ? "收集箱" : list.name) : ""}
        </span>
        {task.repeat_rule && completions.length > 0 && (
          <span
            className="flex items-center gap-1"
            title={`上次完成：${format(new Date(completions[0].completed_at), "M月d日 HH:mm")}`}
          >
            <RepeatIcon className="size-3.5" />
            已完成 {completions.length} 次
          </span>
        )}
        {!!focus?.task_focus_seconds && (
          <span className="flex items-center gap-1" title="累计专注">
            <TimerIcon className="size-3.5" />
            {focus.task_pomos ? `${focus.task_pomos} 个番茄 · ` : ""}
            {formatDuration(focus.task_focus_seconds)}
          </span>
        )}
        <span>
          {task.completed_at
            ? `${task.status === "wont_do" ? "放弃于" : "完成于"} ${format(new Date(task.completed_at), "M月d日 HH:mm")}`
            : `创建于 ${format(new Date(task.created_at), "M月d日 HH:mm")}`}
        </span>
      </div>
    </div>
  )
}

export function TaskDetail({ taskId }: { taskId: string }) {
  const { data: task, isLoading, isError } = useTask(taskId)
  const [, select] = useSelectedTask()

  if (isLoading) {
    return (
      <div className="space-y-3 p-4">
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-1/2" />
      </div>
    )
  }
  if (isError || !task) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-muted-foreground">
        找不到这个任务
        <Button variant="outline" size="sm" onClick={() => select(null)}>
          关闭
        </Button>
      </div>
    )
  }
  return <DetailBody key={task.id} task={task} />
}
