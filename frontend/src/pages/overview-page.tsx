import { useNavigate, useSearchParams } from "react-router"
import { formatDistanceToNow, parseISO } from "date-fns"
import { zhCN } from "date-fns/locale"
import { toast } from "sonner"
import { LoaderCircleIcon, NetworkIcon, RefreshCwIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { SidebarTrigger } from "@/components/ui/sidebar"
import {
  STAGE_LABELS,
  useOverview,
  useRefreshKnowledge,
  type KnowledgeStatus,
  type OverviewTopic,
  type OverviewWindow,
} from "@/features/knowledge/api"
import { Sparkline, TopicGraph } from "@/features/knowledge/topic-graph"

const WINDOWS: { value: OverviewWindow; label: string }[] = [
  { value: 14, label: "2 周" },
  { value: 30, label: "1 个月" },
  { value: 90, label: "3 个月" },
]
const MAIN_LINES = 8

function Progress({ status }: { status: KnowledgeStatus }) {
  const run = status.run
  if (!run) return null
  const p = run.progress
  const pct = p && p.total ? Math.round((p.done / p.total) * 100) : null
  return (
    <div className="grid gap-1.5 rounded-lg border bg-card px-3 py-2.5 text-sm">
      <div className="flex items-center gap-2">
        <LoaderCircleIcon className="size-4 animate-spin text-muted-foreground" />
        <span className="font-medium">{run.status === "queued" ? "排队中，稍后开始更新总览" : run.status === "waiting_auth" ? "等待 Codex 重新登录" : "正在更新总览"}</span>
        {p && (
          <span className="text-muted-foreground">
            {STAGE_LABELS[p.stage]} {p.done}/{p.total}
          </span>
        )}
      </div>
      {pct !== null && (
        <div className="h-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${pct}%` }} />
        </div>
      )}
    </div>
  )
}

function MainLine({ topic, rank, onOpen }: { topic: OverviewTopic; rank: number; onOpen: () => void }) {
  return (
    <li>
      <button type="button" onClick={onOpen} className="grid w-full gap-0.5 rounded-md px-2 py-2 text-left hover:bg-accent/60">
        <span className="flex items-center gap-2">
          <span className="w-4 shrink-0 text-xs text-muted-foreground tabular-nums">{rank}</span>
          <span className={cn("size-2 shrink-0 rounded-full", topic.scope === "personal" ? "bg-amber-500/80" : "bg-sky-600/80")} />
          <span className="min-w-0 flex-1 truncate text-sm font-medium">{topic.name}</span>
          <Sparkline weeks={topic.weeks} />
        </span>
        {topic.status && <span className="line-clamp-2 pl-8 text-xs text-muted-foreground">{topic.status}</span>}
        <span className="pl-8 text-[11px] text-muted-foreground">
          {topic.open_count > 0 ? `${topic.open_count} 件未完成` : "没有未完成"}
          {topic.last_active && ` · ${formatDistanceToNow(parseISO(topic.last_active), { locale: zhCN, addSuffix: true })}有动静`}
        </span>
      </button>
    </li>
  )
}

/** Topic graph weighted by recent activity, so the current main lines stand out (§8.9). */
export function OverviewPage() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const picked = Number(params.get("window"))
  const span: OverviewWindow = WINDOWS.some((w) => w.value === picked) ? (picked as OverviewWindow) : 30
  const { data, isLoading, error } = useOverview(span)
  const refresh = useRefreshKnowledge()
  const open = (id: string) => navigate(`/topics/${id}`)
  const busy = !!data?.knowledge.run || refresh.isPending
  const active = (data?.topics ?? []).filter((t) => t.activity > 0)
  const idle = (data?.topics ?? []).filter((t) => t.activity <= 0)

  const start = () =>
    refresh.mutate(undefined, {
      onSuccess: () => toast.success("已开始更新总览"),
      onError: (err) => toast.error(err.message),
    })

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-12 shrink-0 items-center gap-2 px-3">
        <SidebarTrigger />
        <h1 className="text-base font-semibold">总览</h1>
        <div className="ml-auto flex items-center gap-1">
          <ToggleGroup
            type="single"
            size="sm"
            variant="outline"
            value={String(span)}
            onValueChange={(v) => v && setParams((prev) => { const next = new URLSearchParams(prev); next.set("window", v); return next }, { replace: true })}
          >
            {WINDOWS.map((w) => (
              <ToggleGroupItem key={w.value} value={String(w.value)} className="px-2.5">
                {w.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          {!!data?.topics.length && (
            <Button variant="ghost" size="icon-sm" aria-label="刷新总览" title="合并实体、重新归纳主题并更新来龙去脉" disabled={busy} onClick={start}>
              <RefreshCwIcon className={cn(busy && "animate-spin")} />
            </Button>
          )}
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-4 px-3 pb-24 sm:px-6">
          {isLoading ? (
            <Skeleton className="h-[460px]" />
          ) : error ? (
            <div className="py-16 text-center text-sm text-muted-foreground">{error.message}</div>
          ) : !data ? null : (
            <>
              <Progress status={data.knowledge} />
              {data.topics.length === 0 ? (
                !data.knowledge.run && (
                  <div className="mx-auto grid max-w-md justify-items-center gap-3 py-16 text-center">
                    <NetworkIcon className="size-8 text-muted-foreground" />
                    <h2 className="text-base font-medium">还没有主题</h2>
                    <p className="text-sm text-muted-foreground">
                      第一次构建时，Agent 会通读全部任务（设置里标为「不纳入」的清单除外），抽取实体、归纳主题并写出每条主线的来龙去脉。一千多条任务大约需要 45 分钟，会占用 Codex 额度。之后每晚只处理新增和改动的任务。
                    </p>
                    <Button onClick={start} disabled={busy}>
                      开始构建
                    </Button>
                  </div>
                )
              ) : (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
                  <TopicGraph topics={data.topics} edges={data.edges} onOpen={open} />
                  <section className="grid grid-cols-1 content-start gap-1">
                    <h2 className="px-2 text-sm font-medium">最近的主线</h2>
                    {active.length ? (
                      <ol className="grid grid-cols-1">
                        {active.slice(0, MAIN_LINES).map((t, i) => (
                          <MainLine key={t.id} topic={t} rank={i + 1} onOpen={() => open(t.id)} />
                        ))}
                      </ol>
                    ) : (
                      <p className="px-2 py-4 text-sm text-muted-foreground">这段时间没有动静，换个更长的时间范围看看。</p>
                    )}
                    {active.length + idle.length > MAIN_LINES && (
                      <details className="px-2 pt-2 text-sm">
                        <summary className="cursor-pointer text-muted-foreground">其他 {active.length + idle.length - Math.min(active.length, MAIN_LINES)} 个主题</summary>
                        <ul className="grid grid-cols-1 gap-0.5 pt-1">
                          {[...active.slice(MAIN_LINES), ...idle].map((t) => (
                            <li key={t.id}>
                              <button type="button" onClick={() => open(t.id)} className="w-full truncate rounded px-1 py-0.5 text-left text-muted-foreground hover:bg-accent/60 hover:text-foreground">
                                {t.name}
                              </button>
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </section>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
