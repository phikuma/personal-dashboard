import { useState } from "react"
import { Link } from "react-router"
import { format } from "date-fns"
import { toast } from "sonner"
import { ChevronRightIcon, HistoryIcon, LoaderCircleIcon, SparklesIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  KIND_LABELS,
  isActive,
  isExecution,
  refineResult,
  useCancelRun,
  useRefine,
  useRefreshTaskOnRunFinish,
  useTaskRuns,
  type AgentRun,
} from "@/features/agent/api"
import { ExecutionCard } from "@/features/agent/execution-card"
import { HandoffDialog } from "@/features/agent/handoff-dialog"
import { RefineCard } from "@/features/agent/refine-card"
import { RunLog } from "@/features/agent/run-log"
import type { Task } from "@/lib/api/types"

function statusText(run: AgentRun) {
  if (run.kind === "deliver") return "已交付"
  const verb = run.kind === "refine" ? "完善" : run.kind === "triage" ? "分析" : "执行"
  switch (run.status) {
    case "queued":
      return "排队中"
    case "running":
      return `${verb}中`
    case "waiting_auth":
      return "等待 Codex 重新登录"
    case "succeeded":
      return `${verb}完成`
    case "failed":
      return `${verb}失败`
    case "cancelled":
      return "已取消"
  }
}

/** Header button: the agent fills in details, related tasks, priority and due date. You still do the task. */
export function AgentRefineButton({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const refine = useRefine()
  const busy = isActive(runs[0]) || refine.isPending
  const label = busy ? "Agent 正在处理" : "让 Agent 完善：补充细节、找关联任务、定优先级和截止日期"

  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label="让 Agent 完善"
      title={label}
      disabled={busy || task.status !== "open" || !!task.deleted_at}
      onClick={() => refine.mutate(task.id, { onError: (err) => toast.error(err.message) })}
    >
      {busy ? <LoaderCircleIcon className="animate-spin" /> : <SparklesIcon />}
    </Button>
  )
}

function RunHistory({ runs, selected, onSelect }: { runs: AgentRun[]; selected: string; onSelect: (id: string) => void }) {
  return (
    <ol className="grid gap-0.5 rounded-md bg-muted/50 p-1">
      {runs.map((run) => (
        <li key={run.id}>
          <button
            type="button"
            onClick={() => onSelect(run.id)}
            className={cn(
              "flex w-full items-center gap-2 rounded px-2 py-1 text-left text-xs hover:bg-accent",
              run.id === selected && "bg-accent",
            )}
          >
            <span className="w-16 shrink-0">{KIND_LABELS[run.kind]}</span>
            <span className={cn("flex-1", run.status === "failed" && "text-red-500")}>{statusText(run)}</span>
            <span className="text-muted-foreground tabular-nums">{format(new Date(run.created_at), "M/d HH:mm")}</span>
          </button>
        </li>
      ))}
    </ol>
  )
}

/** Agent activity on one task: refine results, execution results and review, run history. */
export function AgentPanel({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const latest = runs[0]
  useRefreshTaskOnRunFinish(latest)
  const refine = useRefine()
  const cancel = useCancelRun()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [logOpen, setLogOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [shown, setShown] = useState<boolean | null>(null)
  const [openedAt] = useState(() => Date.now())
  const [handingOff, setHandingOff] = useState(false)

  if (!latest) return null
  const run = runs.find((r) => r.id === selectedId) ?? latest
  const isLatest = run.id === latest.id
  const active = isActive(run)
  const refined = refineResult(run)
  // Fresh results open by themselves; older ones stay folded behind a button.
  const recent = !!run.finished_at && openedAt - new Date(run.finished_at).getTime() < 3_600_000
  const open = shown ?? (!isLatest || recent || !!refined?.questions.length)
  const reviewing = isLatest && !active && isExecution(run) && task.agent_state === "awaiting_review"

  return (
    <section className="grid grid-cols-1 gap-2">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        {active ? <LoaderCircleIcon className="size-3.5 animate-spin" /> : <SparklesIcon className="size-3.5" />}
        <span className={cn(run.status === "failed" && "text-red-500")}>
          Agent · {statusText(run)}
          {!isLatest && `（${format(new Date(run.created_at), "M/d HH:mm")}）`}
        </span>
        <div className="ml-auto flex items-center gap-1">
          {active && (
            <Button variant="ghost" size="xs" onClick={() => cancel.mutate(run.id)}>
              取消
            </Button>
          )}
          {!active && refined && (
            <Button variant="ghost" size="xs" onClick={() => setShown(!open)}>
              {open ? "收起" : "查看结果"}
            </Button>
          )}
          {!active && isLatest && run.kind === "refine" && (
            <Button
              variant="ghost"
              size="xs"
              disabled={refine.isPending || task.status !== "open"}
              onClick={() => refine.mutate(task.id, { onError: (err) => toast.error(err.message) })}
            >
              {run.status === "failed" ? "重试" : "重新完善"}
            </Button>
          )}
          {runs.length > 1 && (
            <Button
              variant="ghost"
              size="icon-xs"
              aria-label="运行历史"
              className={cn(historyOpen && "bg-accent")}
              onClick={() => setHistoryOpen((o) => !o)}
            >
              <HistoryIcon />
            </Button>
          )}
        </div>
      </div>

      {historyOpen && (
        <RunHistory
          runs={runs}
          selected={run.id}
          onSelect={(id) => {
            setSelectedId(id === latest.id ? null : id)
            setShown(true)
          }}
        />
      )}

      {run.status === "waiting_auth" && (
        <p className="text-sm text-muted-foreground">
          Codex 登录已失效，任务会在重新登录后自动继续。<Link to="/settings" className="underline">去设置</Link>
        </p>
      )}

      {run.status === "failed" && !isExecution(run) && <p className="text-sm text-red-500">{run.error ?? "未知错误"}</p>}
      {refined && open && (
        <RefineCard task={task} result={refined} busy={refine.isPending} onHandOff={() => setHandingOff(true)} />
      )}
      <HandoffDialog task={task} open={handingOff} onOpenChange={setHandingOff} />

      {isExecution(run) && !active && (isLatest || open) && <ExecutionCard task={task} run={run} reviewing={reviewing} />}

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
            <RunLog key={run.id} runId={run.id} />
          </div>
        )}
      </div>
    </section>
  )
}
