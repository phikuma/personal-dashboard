import { forwardRef, type HTMLAttributes } from "react"

import { cn } from "@/lib/utils"
import { TaskCheckbox } from "@/components/task/task-checkbox"
import { useUpdateTask } from "@/features/tasks/api"
import { TaskMeta } from "@/features/tasks/task-meta"
import type { Task } from "@/lib/api/types"

type Props = Omit<HTMLAttributes<HTMLDivElement>, "onSelect"> & {
  task: Task
  selected?: boolean
  onSelect?: () => void
  dragging?: boolean
}

/** Kanban card: checkbox + wrapping title, indicators underneath. */
export const TaskCard = forwardRef<HTMLDivElement, Props>(function TaskCard(
  { task, selected, onSelect, dragging, className, onKeyDown, ...rest },
  ref,
) {
  const updateTask = useUpdateTask()
  const done = task.status !== "open"
  const hasMeta = !!task.content || task.subtask_total > 0 || task.tag_ids.length > 0 || (!done && (task.due_date || task.due_at || task.start_date || task.start_at))

  return (
    <div
      ref={ref}
      role="button"
      tabIndex={0}
      data-selected={selected}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter") onSelect?.()
        onKeyDown?.(e)
      }}
      className={cn(
        "flex cursor-default gap-2 rounded-lg border bg-background px-3 py-2.5 shadow-xs outline-none select-none",
        "hover:border-ring/60 focus-visible:ring-2 focus-visible:ring-ring/50 data-[selected=true]:border-ring",
        dragging && "rotate-1 shadow-lg",
        className,
      )}
      {...rest}
    >
      <TaskCheckbox
        className="mt-0.5"
        checked={done}
        priority={task.priority}
        onCheckedChange={(checked) => updateTask.mutate({ id: task.id, body: { status: checked ? "done" : "open" } })}
      />
      <div className="grid min-w-0 flex-1 gap-1.5">
        <span className={cn("line-clamp-3 text-sm break-words", done && "text-muted-foreground line-through")}>
          {task.title}
        </span>
        {hasMeta && <TaskMeta task={task} className="flex-wrap" />}
      </div>
    </div>
  )
})
