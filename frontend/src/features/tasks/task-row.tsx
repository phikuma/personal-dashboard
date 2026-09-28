import { forwardRef, type HTMLAttributes } from "react"
import { ChevronRightIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { TaskCheckbox } from "@/components/task/task-checkbox"
import { useUpdateTask } from "@/features/tasks/api"
import { TaskMeta } from "@/features/tasks/task-meta"
import type { Task } from "@/lib/api/types"

type Props = Omit<HTMLAttributes<HTMLDivElement>, "onSelect"> & {
  task: Task
  depth?: number
  hasChildren?: boolean
  expanded?: boolean
  onToggleExpand?: () => void
  selected?: boolean
  onSelect?: () => void
  listName?: string
  dragging?: boolean
}

export const TaskRow = forwardRef<HTMLDivElement, Props>(function TaskRow(
  {
    task,
    depth = 0,
    hasChildren,
    expanded,
    onToggleExpand,
    selected,
    onSelect,
    listName,
    dragging,
    className,
    style,
    onKeyDown,
    ...rest
  },
  ref,
) {
  const updateTask = useUpdateTask()
  const done = task.status !== "open"
  const trashed = !!task.deleted_at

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
      style={{ ...style, paddingLeft: `${0.5 + depth * 1.5}rem` }}
      className={cn(
        "group/row flex min-h-9 cursor-default items-center gap-2 rounded-md pr-2 outline-none select-none",
        "hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring/50 data-[selected=true]:bg-accent",
        dragging && "bg-background opacity-90 shadow-lg ring-1 ring-border",
        className,
      )}
      {...rest}
    >
      <button
        type="button"
        aria-label={expanded ? "收起子任务" : "展开子任务"}
        onClick={(e) => {
          e.stopPropagation()
          onToggleExpand?.()
        }}
        className={cn(
          "-mr-1 flex size-4 shrink-0 items-center justify-center text-muted-foreground",
          !hasChildren && "invisible",
        )}
      >
        <ChevronRightIcon className={cn("size-3.5 transition-transform", expanded && "rotate-90")} />
      </button>
      <TaskCheckbox
        checked={done}
        priority={task.priority}
        onCheckedChange={(checked) =>
          !trashed && updateTask.mutate({ id: task.id, body: { status: checked ? "done" : "open" } })
        }
      />
      <span className={cn("min-w-0 flex-1 truncate text-sm", done && "text-muted-foreground line-through")}>
        {task.title || <span className="text-muted-foreground">无标题</span>}
      </span>
      <TaskMeta task={task} listName={listName} className="shrink-0" compact />
    </div>
  )
})
