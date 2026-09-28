import { useState } from "react"
import { addDays } from "date-fns"
import { PlusIcon } from "lucide-react"

import { toDateString } from "@/lib/dates"
import { useCreateTask, type TaskScope } from "@/features/tasks/api"
import type { TaskCreate } from "@/lib/api/types"

/** Defaults for a task created from a given page, so it shows up where it was typed. */
function defaultsFor(scope: TaskScope): Omit<TaskCreate, "title"> {
  const today = new Date()
  switch (scope.kind) {
    case "list":
      return { list_id: scope.listId }
    case "tag":
      return { tag_ids: [scope.tagId] }
    case "view":
      if (scope.view === "today" || scope.view === "next7") {
        return { is_all_day: true, due_date: toDateString(today) }
      }
      if (scope.view === "tomorrow") return { is_all_day: true, due_date: toDateString(addDays(today, 1)) }
      return {}
  }
}

export function QuickAdd({ scope, placeholder }: { scope: TaskScope; placeholder: string }) {
  const [title, setTitle] = useState("")
  const createTask = useCreateTask()

  return (
    <form
      className="mb-2 flex h-10 items-center gap-2 rounded-lg bg-muted/60 px-3 focus-within:bg-background focus-within:ring-2 focus-within:ring-ring/40"
      onSubmit={(e) => {
        e.preventDefault()
        const trimmed = title.trim()
        if (!trimmed) return
        createTask.mutate({ title: trimmed, ...defaultsFor(scope) })
        setTitle("")
      }}
    >
      <PlusIcon className="size-4 text-muted-foreground" />
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder={placeholder}
        enterKeyHint="done"
        className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
      />
    </form>
  )
}
