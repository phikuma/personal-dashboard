import { Link, useParams } from "react-router"
import { format } from "date-fns"
import { toast } from "sonner"
import { CheckCircle2Icon, CircleIcon, CircleSlashIcon, NetworkIcon, XIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Markdown } from "@/components/markdown"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useTopic, useTopicMembership, type TopicDetail } from "@/features/knowledge/api"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import { PageFrame } from "@/pages/task-page"

const STATUS_ICON = { open: CircleIcon, done: CheckCircle2Icon, wont_do: CircleSlashIcon } as const
const KIND_LABELS = { project: "项目", system: "系统", org: "机构", person: "人", topic: "主题词" } as const

function Tasks({ topic }: { topic: TopicDetail }) {
  const [, select] = useSelectedTask()
  const { remove, add } = useTopicMembership(topic.id)
  // Newest month first reads better on a long line of work.
  const months = new Map<string, TopicDetail["tasks"]>()
  for (const t of [...topic.tasks].reverse()) {
    const key = format(new Date(t.created_at), "yyyy年M月")
    months.set(key, [...(months.get(key) ?? []), t])
  }
  const takeOut = (taskId: string, title: string) =>
    remove.mutate(taskId, {
      onSuccess: () =>
        toast.success(`已把「${title}」移出这个主题`, {
          description: "之后刷新也不会再加回来。",
          action: { label: "撤销", onClick: () => add.mutate(taskId) },
        }),
      onError: (err) => toast.error(err.message),
    })

  return (
    <section className="grid grid-cols-1 gap-3">
      <h2 className="text-sm font-medium">相关任务 {topic.tasks.length}</h2>
      {[...months].map(([month, tasks]) => (
        <div key={month} className="grid grid-cols-1 gap-0.5">
          <div className="text-xs text-muted-foreground">{month}</div>
          <ul className="-mx-2 grid grid-cols-1">
            {tasks.map((t) => {
              const Icon = STATUS_ICON[t.status]
              return (
                <li key={t.task_id} className="group flex items-center gap-2 rounded-md px-2 py-1 hover:bg-accent/60">
                  <Icon className={cn("size-4 shrink-0", t.status === "done" ? "text-emerald-600 dark:text-emerald-500" : "text-muted-foreground")} />
                  <button
                    type="button"
                    className={cn("min-w-0 flex-1 truncate text-left text-sm", t.status === "wont_do" && "text-muted-foreground line-through")}
                    title={t.reason ?? undefined}
                    onClick={() => select(t.task_id)}
                  >
                    {t.title}
                  </button>
                  <span className="shrink-0 text-xs text-muted-foreground max-sm:hidden">{t.list_name}</span>
                  <span className="w-12 shrink-0 text-right text-xs text-muted-foreground tabular-nums">{format(new Date(t.created_at), "M/d")}</span>
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`移出主题：${t.title}`}
                    className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100 max-sm:opacity-100"
                    onClick={() => takeOut(t.task_id, t.title)}
                  >
                    <XIcon />
                  </Button>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </section>
  )
}

/** One line of work: its story, what is still open, and every task on it (§8.9). */
export function TopicPage() {
  const { topicId = "" } = useParams()
  const { data: topic, isLoading, error } = useTopic(topicId)

  const actions = (
    <Button variant="ghost" size="sm" asChild>
      <Link to="/overview">
        <NetworkIcon />
        总览
      </Link>
    </Button>
  )

  return (
    <PageFrame title={topic?.name ?? "主题"} actions={actions}>
      {isLoading ? (
        <div className="grid grid-cols-1 gap-2 pt-2">
          <Skeleton className="h-6 w-2/3" />
          <Skeleton className="h-40" />
        </div>
      ) : error || !topic ? (
        <div className="py-16 text-center text-sm text-muted-foreground">{error?.message ?? "找不到这个主题"}</div>
      ) : (
        <div className="grid grid-cols-1 gap-6 pt-1">
          <div className="grid grid-cols-1 gap-2">
            <p className="text-sm text-muted-foreground">{topic.description}</p>
            {topic.status && (
              <div className="rounded-lg border bg-card px-3 py-2 text-sm">
                <span className="font-medium">现状：</span>
                {topic.status}
              </div>
            )}
          </div>
          {topic.open_items.length > 0 && (
            <section className="grid grid-cols-1 gap-1">
              <h2 className="text-sm font-medium">还没做完</h2>
              <ul className="list-disc pl-5 text-sm">
                {topic.open_items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          )}
          <section className="grid grid-cols-1 gap-1">
            <h2 className="text-sm font-medium">来龙去脉</h2>
            {topic.summary ? (
              <>
                <Markdown className="text-sm">{topic.summary}</Markdown>
                <span className="text-xs text-muted-foreground">更新于 {format(new Date(topic.updated_at), "M月d日 HH:mm")}</span>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">还没有写。在总览点刷新后，Agent 会按这里的任务写出来。</p>
            )}
          </section>
          {(topic.entities.length > 0 || topic.neighbors.length > 0) && (
            <section className="grid grid-cols-1 gap-2 text-sm">
              {topic.entities.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-muted-foreground">实体</span>
                  {topic.entities.map((e) => (
                    <span key={e.id} className="rounded-full bg-muted px-2 py-0.5 text-xs" title={KIND_LABELS[e.kind]}>
                      {e.name}
                    </span>
                  ))}
                </div>
              )}
              {topic.neighbors.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-muted-foreground">相关主题</span>
                  {topic.neighbors.map((n) => (
                    <Link key={n.id} to={`/topics/${n.id}`} className="rounded-full border px-2 py-0.5 text-xs hover:bg-accent">
                      {n.name}
                      <span className="ml-1 text-muted-foreground">{n.weight}</span>
                    </Link>
                  ))}
                </div>
              )}
            </section>
          )}
          <Tasks topic={topic} />
        </div>
      )}
    </PageFrame>
  )
}
