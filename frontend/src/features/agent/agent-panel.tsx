import { useState } from "react"
import { Link } from "react-router"
import { format } from "date-fns"
import { toast } from "sonner"
import { BotIcon, ChevronRightIcon, HistoryIcon, LoaderCircleIcon, PlayIcon, SearchIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  KIND_LABELS,
  isActive,
  isExecution,
  triageResult,
  useCancelRun,
  useExecute,
  useRefreshTaskOnRunFinish,
  useTaskRuns,
  useTriage,
  type AgentRun,
} from "@/features/agent/api"
import { AgentComposer, ExecutionCard } from "@/features/agent/execution-card"
import { RunLog } from "@/features/agent/run-log"
import { SuggestionCard } from "@/features/agent/suggestion-card"
import type { Task } from "@/lib/api/types"

function statusText(run: AgentRun) {
  const verb = run.kind === "triage" ? "分析" : "执行"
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

const EXECUTE_PLACEHOLDER = "补充要求（可选）：重点、范围、交付物的格式…（⌘↩ 开始）"

/** Header button: hand the task to the agent, for analysis or straight to execution. */
export function AgentDispatchButton({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const triage = useTriage()
  const execute = useExecute()
  const [composing, setComposing] = useState(false)
  const busy = isActive(runs[0]) || triage.isPending || execute.isPending
  const disabled = busy || task.status !== "open" || !!task.deleted_at
  const onError = (err: Error) => toast.error(err.message)

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" aria-label="派给 Agent" title={busy ? "Agent 正在处理" : "派给 Agent"} disabled={disabled}>
            {busy ? <LoaderCircleIcon className="animate-spin" /> : <BotIcon />}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => triage.mutate(task.id, { onError })}>
            <SearchIcon />
            分析一下
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => setComposing(true)}>
            <PlayIcon />
            直接执行…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={composing} onOpenChange={setComposing}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>让 Agent 执行</DialogTitle>
            <DialogDescription>它会在自己的工作目录里完成「{task.title}」，结束后交给你验收。</DialogDescription>
          </DialogHeader>
          <AgentComposer
            placeholder={EXECUTE_PLACEHOLDER}
            submitLabel="开始执行"
            busy={execute.isPending}
            onCancel={() => setComposing(false)}
            onSubmit={(message) =>
              execute.mutate({ taskId: task.id, message }, { onSuccess: () => setComposing(false), onError })
            }
          />
        </DialogContent>
      </Dialog>
    </>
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

/** Agent state for one task: progress, the triage suggestions, execution results and review. */
export function AgentPanel({ task }: { task: Task }) {
  const { data: runs = [] } = useTaskRuns(task.id)
  const latest = runs[0]
  useRefreshTaskOnRunFinish(latest)
  const triage = useTriage()
  const execute = useExecute()
  const cancel = useCancelRun()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [logOpen, setLogOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [showDone, setShowDone] = useState(false)
  const [composing, setComposing] = useState(false)

  if (!latest) return null
  const run = runs.find((r) => r.id === selectedId) ?? latest
  const isLatest = run.id === latest.id
  const active = isActive(run)
  const onError = (err: Error) => toast.error(err.message)
  const reanalyze = () => triage.mutate(task.id, { onError })
  const triaged = triageResult(run)
  const pending = isLatest && !!triaged && task.agent_state === "awaiting_decision"
  const reviewing = isLatest && !active && isExecution(run) && task.agent_state === "awaiting_review"

  return (
    <section className="grid grid-cols-1 gap-2">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        {active ? <LoaderCircleIcon className="size-3.5 animate-spin" /> : <BotIcon className="size-3.5" />}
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
          {!active && triaged && !pending && (
            <Button variant="ghost" size="xs" onClick={() => setShowDone((s) => !s)}>
              {showDone ? "收起" : "查看分析"}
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
            setShowDone(true)
          }}
        />
      )}

      {run.status === "waiting_auth" && (
        <p className="text-sm text-muted-foreground">
          Codex 登录已失效，任务会在重新登录后自动继续。<Link to="/settings" className="underline">去设置</Link>
        </p>
      )}

      {run.kind === "triage" && run.status === "failed" && (
        <div className="flex items-center gap-2 text-sm">
          <span className="min-w-0 flex-1 text-red-500">{run.error ?? "未知错误"}</span>
          {isLatest && (
            <Button size="xs" variant="outline" onClick={reanalyze} disabled={triage.isPending}>
              重试
            </Button>
          )}
        </div>
      )}
      {triaged && (pending || showDone) && (
        <SuggestionCard
          task={task}
          result={triaged}
          onReanalyze={reanalyze}
          onExecute={pending ? () => setComposing(true) : undefined}
          busy={triage.isPending || execute.isPending}
        />
      )}
      {pending && composing && (
        <AgentComposer
          placeholder={EXECUTE_PLACEHOLDER}
          submitLabel="开始执行"
          busy={execute.isPending}
          onCancel={() => setComposing(false)}
          onSubmit={(message) =>
            execute.mutate({ taskId: task.id, message }, { onSuccess: () => setComposing(false), onError })
          }
        />
      )}

      {isExecution(run) && !active && (isLatest || showDone) && <ExecutionCard task={task} run={run} reviewing={reviewing} />}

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
