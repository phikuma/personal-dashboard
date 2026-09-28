import { Link } from "react-router"
import { NetworkIcon } from "lucide-react"

import { useTaskTopics } from "@/features/knowledge/api"

/** The topics a task belongs to, linking to each topic page. Renders nothing when there are none. */
export function TaskTopics({ taskId }: { taskId: string }) {
  const { data: topics = [] } = useTaskTopics(taskId)
  if (!topics.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5 px-1 text-xs">
      <NetworkIcon className="size-3.5 text-muted-foreground" aria-label="所属主题" />
      {topics.map((t) => (
        <Link key={t.id} to={`/topics/${t.id}`} className="rounded-full border px-2 py-0.5 hover:bg-accent">
          {t.name}
        </Link>
      ))}
    </div>
  )
}
