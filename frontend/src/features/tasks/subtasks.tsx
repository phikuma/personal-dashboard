import { useState } from "react"
import { PlusIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { TaskCheckbox } from "@/components/task/task-checkbox"
import { useCreateTask, useTasks, useUpdateTask } from "@/features/tasks/api"
import { bySortKey } from "@/features/tasks/tree"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { Task } from "@/lib/api/types"

/** Direct children of a task, with inline add. Clicking a subtask opens it in the detail pane. */
export function Subtasks({ parent, disabled }: { parent: Task; disabled?: boolean }) {
  const { data: listTasks = [] } = useTasks({ kind: "list", listId: parent.list_id }, "all")
  const createTask = useCreateTask()
  const updateTask = useUpdateTask()
  const [, select] = useSelectedTask()
  const [title, setTitle] = useState("")

  const children = listTasks.filter((t) => t.parent_id === parent.id).sort(bySortKey)

  return (
    <div className="grid gap-0.5">
      {children.map((child) => {
        const done = child.status !== "open"
        return (
          <div
            key={child.id}
            role="button"
            tabIndex={0}
            onClick={() => select(child.id)}
            onKeyDown={(e) => e.key === "Enter" && select(child.id)}
            className="flex h-8 items-center gap-2 rounded-md px-1 hover:bg-accent/60"
          >
            <TaskCheckbox
              checked={done}
              priority={child.priority}
              onCheckedChange={(checked) =>
                updateTask.mutate({ id: child.id, body: { status: checked ? "done" : "open" } })
              }
            />
            <span className={cn("truncate text-sm", done && "text-muted-foreground line-through")}>{child.title}</span>
          </div>
        )
      })}
      {!disabled && (
        <form
          className="flex h-8 items-center gap-2 px-1"
          onSubmit={(e) => {
            e.preventDefault()
            const trimmed = title.trim()
            if (!trimmed) return
            createTask.mutate({ title: trimmed, parent_id: parent.id })
            setTitle("")
          }}
        >
          <PlusIcon className="size-4 text-muted-foreground" />
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="添加子任务"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
        </form>
      )}
    </div>
  )
}
