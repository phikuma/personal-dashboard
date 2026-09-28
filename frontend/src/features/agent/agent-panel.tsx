import { useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"
import { BotIcon, ChevronRightIcon, LoaderCircleIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import {
  isActive,
  useCancelRun,
  useRefreshTaskOnRunFinish,
  useTaskRuns,
  useTriage,
  type AgentRun,
} from "@/features/agent/api"
import { RunLog } from "@/features/agent/run-log"
import { SuggestionCard } from "@/features/agent/suggestion-card"
import type { Task } from "@/lib/api/types"

const STATUS_TEXT: Record<AgentRun["status"], string> = {
  queued: "排队中",
  running: "分析中",
  waiting_auth: "等待 Codex 重新登录",
  succeeded: "分析完成",
  failed: "分析失败",
  cancelled: "已取消",
}

/** Header button: hand the task to the agent for triage. */
export function AgentDispatchButton({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const triage = useTriage()
  const busy = isActive(runs[0]) || triage.isPending
  const disabled = busy || task.status !== "open" || !!task.deleted_at
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="派给 Agent 分析"
          disabled={disabled}
          onClick={() => triage.mutate(task.id, { onError: (err) => toast.error(err.message) })}
        >
          {busy ? <LoaderCircleIcon className="animate-spin" /> : <BotIcon />}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{busy ? "Agent 正在处理" : "派给 Agent 分析"}</TooltipContent>
    </Tooltip>
  )
}

/** Agent state for one task: progress, failures, and the triage suggestions. */
export function AgentPanel({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const latest = runs[0]
  useRefreshTaskOnRunFinish(latest)
  const triage = useTriage()
  const cancel = useCancelRun()
  const [logOpen, setLogOpen] = useState(false)
  const [showDone, setShowDone] = useState(false)

  if (!latest) return null
  const active = isActive(latest)
  const reanalyze = () => triage.mutate(task.id, { onError: (err) => toast.error(err.message) })
  const pending = latest.status === "succeeded" && latest.result && task.agent_state === "awaiting_decision"

  return (
    <section className="grid gap-2">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        {active ? <LoaderCircleIcon className="size-3.5 animate-spin" /> : <BotIcon className="size-3.5" />}
        <span className={cn(latest.status === "failed" && "text-red-500")}>Agent · {STATUS_TEXT[latest.status]}</span>
        {active && (
          <Button variant="ghost" size="xs" className="ml-auto" onClick={() => cancel.mutate(latest.id)}>
            取消
          </Button>
        )}
        {!active && latest.status === "succeeded" && !pending && latest.result && (
          <Button variant="ghost" size="xs" className="ml-auto" onClick={() => setShowDone((s) => !s)}>
            {showDone ? "收起" : "查看上次分析"}
          </Button>
        )}
      </div>

      {latest.status === "waiting_auth" && (
        <p className="text-sm text-muted-foreground">
          Codex 登录已失效，任务会在重新登录后自动继续。<Link to="/settings" className="underline">去设置</Link>
        </p>
      )}
      {latest.status === "failed" && (
        <div className="flex items-center gap-2 text-sm">
          <span className="min-w-0 flex-1 text-red-500">{latest.error ?? "未知错误"}</span>
          <Button size="xs" variant="outline" onClick={reanalyze} disabled={triage.isPending}>
            重试
          </Button>
        </div>
      )}
      {latest.result && (pending || showDone) && (
        <SuggestionCard task={task} result={latest.result} onReanalyze={reanalyze} busy={triage.isPending} />
      )}

      <div>
        <button
          type="button"
          onClick={() => setLogOpen((o) => !o)}
          className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ChevronRightIcon className={cn("size-3.5 transition-transform", (logOpen || active) && "rotate-90")} />
          运行记录
        </button>
        {(logOpen || active) && (
          <div className="pt-2">
            <RunLog key={latest.id} runId={latest.id} />
          </div>
        )}
      </div>
    </section>
  )
}
