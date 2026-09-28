import { BotIcon, ListChecksIcon, PaperclipIcon, RepeatIcon, TextIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { DueLabel } from "@/components/task/due-label"
import { useTags } from "@/features/tags/api"
import type { Task } from "@/lib/api/types"

type Props = { task: Task; listName?: string; className?: string; compact?: boolean }

/** Small indicators after a task title: description, subtask progress, tags, list, due date. */
export function TaskMeta({ task, listName, className, compact }: Props) {
  const { data: tags = [] } = useTags()
  const taskTags = tags.filter((t) => task.tag_ids.includes(t.id))
  const done = task.status !== "open"

  return (
    <div className={cn("flex items-center gap-2 text-xs text-muted-foreground", className)}>
      {(task.agent_state || (task.assignee === "agent" && task.repeat_rule)) && (
        <BotIcon
          className={cn(
            "size-3.5",
            (task.agent_state === "awaiting_decision" || task.agent_state === "awaiting_review") && "text-primary",
          )}
        />
      )}
      {task.content && <TextIcon className="size-3.5" />}
      {task.repeat_rule && <RepeatIcon className="size-3.5" />}
      {task.attachment_count > 0 && <PaperclipIcon className="size-3.5" />}
      {task.subtask_total > 0 && (
        <span className="flex items-center gap-0.5">
          <ListChecksIcon className="size-3.5" />
          {task.subtask_done}/{task.subtask_total}
        </span>
      )}
      {taskTags.map((tag) => (
        <span
          key={tag.id}
          className={cn("max-w-20 truncate rounded-sm bg-muted px-1.5 py-0.5", compact && "max-sm:hidden")}
          style={tag.color ? { color: tag.color, backgroundColor: `${tag.color}1a` } : undefined}
        >
          {tag.name}
        </span>
      ))}
      {listName && <span className={cn("max-w-24 truncate", compact && "max-sm:hidden")}>{listName}</span>}
      {!done && <DueLabel task={task} />}
    </div>
  )
}
