import { useState, type ReactNode } from "react"
import { toast } from "sonner"
import { useNavigate } from "react-router"
import { ChevronRightIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Markdown } from "@/components/markdown"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"
import { KIND_LABELS, executeResult, useFollowup, useRunDiff, type AgentRun, type ExecuteResult } from "@/features/agent/api"
import { DiffView } from "@/features/agent/diff-view"
import { IMPORT_DIR, driveUrl, parentOf, useDriveMutations } from "@/features/drive/api"
import { FilePreview } from "@/features/drive/file-preview"
import { FileIcon } from "@/features/drive/file-icon"
import { useCreateTask, useTasks, useUpdateTask } from "@/features/tasks/api"
import type { Task } from "@/lib/api/types"

const OUTCOMES: Record<NonNullable<ExecuteResult["outcome"]>, { label: string; className: string }> = {
  done: { label: "已完成", className: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" },
  partial: { label: "部分完成", className: "bg-amber-500/15 text-amber-600 dark:text-amber-400" },
  blocked: { label: "受阻", className: "bg-red-500/15 text-red-600 dark:text-red-400" },
}

function Section({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-1">
      <span className="text-xs text-muted-foreground">{label}</span>
      {children}
    </div>
  )
}

/** Composer for a message to the agent: execute notes or review feedback. */
export function AgentComposer({
  placeholder,
  submitLabel,
  required,
  busy,
  onSubmit,
  onCancel,
}: {
  placeholder: string
  submitLabel: string
  required?: boolean
  busy?: boolean
  onSubmit: (message: string) => void
  onCancel: () => void
}) {
  const [text, setText] = useState("")
  return (
    <div className="grid gap-2">
      <Textarea
        autoFocus
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
        className="min-h-20 text-sm"
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && (!required || text.trim())) onSubmit(text)
        }}
      />
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onCancel}>
          取消
        </Button>
        <Button size="sm" disabled={busy || (required && !text.trim())} onClick={() => onSubmit(text)}>
          {submitLabel}
        </Button>
      </div>
    </div>
  )
}

function NextSteps({ task, steps, disabled }: { task: Task; steps: string[]; disabled: boolean }) {
  const createTask = useCreateTask()
  const { data: listTasks = [] } = useTasks({ kind: "list", listId: task.list_id }, "all")
  const existing = new Set(listTasks.filter((t) => t.parent_id === task.id).map((t) => t.title))
  const [picked, setPicked] = useState<Set<number>>(() => new Set())
  const [working, setWorking] = useState(false)

  const adopt = async () => {
    setWorking(true)
    try {
      for (const [i, title] of steps.entries()) {
        if (picked.has(i) && !existing.has(title)) await createTask.mutateAsync({ title, parent_id: task.id })
      }
      setPicked(new Set())
    } finally {
      setWorking(false)
    }
  }

  return (
    <Section label="建议的后续">
      <div className="grid gap-1">
        {steps.map((title, i) => {
          const exists = existing.has(title)
          return (
            <label key={i} className={cn("flex items-start gap-2 text-sm", exists && "text-muted-foreground")}>
              <Checkbox
                className="mt-0.5"
                checked={exists || picked.has(i)}
                disabled={exists || disabled}
                onCheckedChange={(on) =>
                  setPicked((prev) => {
                    const next = new Set(prev)
                    if (on) next.add(i)
                    else next.delete(i)
                    return next
                  })
                }
              />
              {title}
              {exists && <span className="text-xs">（已是子任务）</span>}
            </label>
          )
        })}
      </div>
      {picked.size > 0 && (
        <div>
          <Button size="xs" variant="outline" disabled={working || disabled} onClick={adopt}>
            采纳为子任务
          </Button>
        </div>
      )}
    </Section>
  )
}

/** Agent output paths are relative to its home; tolerate absolute ones too. */
const homePath = (path: string) => (path.startsWith("/") ? (path.split("/agent/").pop() ?? path) : path)

/** Files in the agent's home, or (for a delivery) already copied into the drive. */
function ProducedFiles({ paths, root }: { paths: string[]; root: "agent" | "drive" }) {
  const navigate = useNavigate()
  const { importFromAgent } = useDriveMutations()
  const [preview, setPreview] = useState<number | null>(null)
  const files = paths.map((p) => {
    const path = root === "agent" ? homePath(p) : p
    return { root, path, name: path.split("/").pop() ?? path, mime: null, size: null }
  })
  return (
    <>
      <ul className="grid grid-cols-1 gap-0.5">
        {files.map((file, i) => {
          return (
            <li key={file.path} className="group flex items-center gap-1.5 text-xs">
              <FileIcon name={file.name} className="size-3.5 shrink-0 text-muted-foreground" />
              <button
                type="button"
                onClick={() => setPreview(i)}
                title={file.path}
                className="min-w-0 flex-1 truncate text-left font-mono hover:underline"
              >
                {file.path}
              </button>
              {root === "agent" && (
              <Button
                variant="ghost"
                size="xs"
                className="shrink-0"
                disabled={importFromAgent.isPending}
                onClick={() =>
                  importFromAgent.mutate(
                    { path: file.path, to: IMPORT_DIR },
                    {
                      onSuccess: (entry) =>
                        toast.success(`已收进云盘「${entry.path}」`, {
                          action: { label: "打开", onClick: () => navigate(driveUrl("drive", parentOf(entry.path))) },
                        }),
                      onError: (err) => toast.error(err.message),
                    },
                  )
                }
              >
                收进云盘
              </Button>
              )}
            </li>
          )
        })}
      </ul>
      <FilePreview files={files} index={preview} onIndexChange={setPreview} />
    </>
  )
}

function Changes({ run }: { run: AgentRun }) {
  const [open, setOpen] = useState(false)
  const { data: diff, isLoading, error } = useRunDiff(run, open)
  if (!run.commit_before || !run.commit_after) return null
  return (
    <div className="grid grid-cols-1 gap-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
      >
        <ChevronRightIcon className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        文件改动{diff ? `（${diff.files.length} 个文件）` : ""}
      </button>
      {open &&
        (isLoading ? (
          <Skeleton className="h-16 w-full" />
        ) : error ? (
          <p className="text-xs text-red-500">{error.message}</p>
        ) : (
          diff && <DiffView diff={diff} />
        ))}
    </div>
  )
}

type Props = {
  task: Task
  run: AgentRun
  /** The latest run while the task awaits review: show the review actions. */
  reviewing: boolean
}

/** Result of an execute / followup / scheduled run, with the review actions. */
export function ExecutionCard({ task, run, reviewing }: Props) {
  const result = executeResult(run)
  const updateTask = useUpdateTask()
  const followup = useFollowup()
  const [composing, setComposing] = useState(false)
  const busy = updateTask.isPending || followup.isPending
  // Hand-over replies are plain conversation: no verdict unless something was delivered.
  const conversational = run.kind === "execute" || run.kind === "followup"
  const outcome = !result
    ? null
    : !result.outcome
      ? { label: "已回复", className: "bg-muted text-muted-foreground" }
      : conversational && result.outcome === "done"
        ? { ...OUTCOMES.done, label: "已交付" }
        : OUTCOMES[result.outcome]

  return (
    <div className="grid grid-cols-1 gap-3 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        {outcome ? (
          <Badge className={cn("border-0", outcome.className)}>{outcome.label}</Badge>
        ) : (
          <Badge className="border-0 bg-red-500/15 text-red-600 dark:text-red-400">
            {run.status === "cancelled" ? "已取消" : "执行失败"}
          </Badge>
        )}
        <span className="text-xs text-muted-foreground">{KIND_LABELS[run.kind]}</span>
      </div>

      {(run.kind === "execute" || run.kind === "followup") && (
        <p className="text-xs text-muted-foreground">
          在 ChatGPT 桌面版里打开远程项目「{task.title}」，可以接着和它聊；做完它会把文件交回这里。
        </p>
      )}

      {run.message && (
        <blockquote className="border-l-2 pl-3 text-xs whitespace-pre-wrap text-muted-foreground">{run.message}</blockquote>
      )}

      {result ? (
        <>
          {!conversational && <p className="text-sm font-medium">{result.summary}</p>}
          {(conversational || result.report !== result.summary) && (
            <div className="max-h-[28rem] overflow-y-auto">
              <Markdown>{result.report}</Markdown>
            </div>
          )}
          {!!result.delivered?.length && (
            <Section label="已交付到云盘">
              <ProducedFiles paths={result.delivered} root="drive" />
            </Section>
          )}
          {result.files.length > 0 && (
            <Section label="产出文件">
              <ProducedFiles paths={result.files} root="agent" />
            </Section>
          )}
          {result.questions.length > 0 && (
            <Section label="需要你答">
              <ul className="grid list-disc gap-0.5 pl-4 text-sm">
                {result.questions.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </Section>
          )}
          {result.next_steps.length > 0 && <NextSteps task={task} steps={result.next_steps} disabled={busy} />}
        </>
      ) : (
        run.error && <p className="text-sm text-red-500">{run.error}</p>
      )}

      <Changes run={run} />

      {reviewing &&
        (composing ? (
          <AgentComposer
            placeholder="回答它的问题，或者说明哪里要改…（⌘↩ 发送）"
            submitLabel="发送"
            required
            busy={busy}
            onCancel={() => setComposing(false)}
            onSubmit={(message) =>
              followup.mutate(
                { taskId: task.id, message },
                { onSuccess: () => setComposing(false), onError: (err) => toast.error(err.message) },
              )
            }
          />
        ) : (
          <div className="flex flex-wrap items-center gap-2 border-t pt-3">
            <Button
              size="sm"
              disabled={busy}
              onClick={() => updateTask.mutate({ id: task.id, body: { status: "done", agent_state: null } })}
            >
              验收通过
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setComposing(true)}>
              追问 / 返工
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto"
              disabled={busy}
              onClick={() => updateTask.mutate({ id: task.id, body: { agent_state: null, assignee: "me" } })}
            >
              收回
            </Button>
          </div>
        ))}
    </div>
  )
}
