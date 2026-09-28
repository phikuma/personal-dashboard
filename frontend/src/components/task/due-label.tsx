import { cn } from "@/lib/utils"
import { formatDue, isOverdue, taskDue, type TaskDateFields } from "@/lib/dates"

export function DueLabel({ task, className }: { task: TaskDateFields; className?: string }) {
  const due = taskDue(task)
  if (!due) return null
  return (
    <span className={cn("shrink-0 text-xs", isOverdue(due) ? "text-red-500" : "text-blue-500", className)}>
      {formatDue(due)}
    </span>
  )
}
