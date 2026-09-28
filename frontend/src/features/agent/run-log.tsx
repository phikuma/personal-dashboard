import { useState } from "react"
import { format } from "date-fns"
import {
  BrainIcon,
  CheckIcon,
  FilePenIcon,
  GlobeIcon,
  MessageSquareIcon,
  PlayIcon,
  RotateCcwIcon,
  TerminalIcon,
  WrenchIcon,
  XIcon,
  type LucideIcon,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { useRunEvents, type RunEvent } from "@/features/agent/api"

type Line = { icon: LucideIcon; text: string; failed?: boolean }

const str = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v))
const clip = (s: string, n = 240) => (s.length > n ? `${s.slice(0, n)}…` : s)

/** One readable line per meaningful Codex event; null for noise. */
function describe(event: RunEvent): Line | null {
  const p = event.payload
  if (event.method === "turn/started") return { icon: PlayIcon, text: "开始" }
  if (event.method === "runner/threadRestarted") return { icon: RotateCcwIcon, text: "原来的会话已失效，开了新会话" }
  if (event.method === "turn/completed") {
    const turn = p.turn as { status?: string; error?: { message?: string } | null } | undefined
    return turn?.status === "completed"
      ? { icon: CheckIcon, text: "完成" }
      : { icon: XIcon, text: `结束：${turn?.error?.message ?? turn?.status ?? "未知"}`, failed: true }
  }
  if (event.method !== "item/completed") return null
  const item = (p.item ?? {}) as Record<string, unknown>
  switch (item.type) {
    case "agentMessage": {
      const text = str(item.text).trim()
      if (!text) return null
      return { icon: MessageSquareIcon, text: text.startsWith("{") ? "输出结果" : clip(text) }
    }
    case "reasoning": {
      const summary = Array.isArray(item.summary) ? item.summary.map(str).join(" ") : ""
      return summary ? { icon: BrainIcon, text: clip(summary) } : null
    }
    case "mcpToolCall": {
      const error = (item.error as { message?: string } | null)?.message
      return {
        icon: WrenchIcon,
        text: `${str(item.tool)}(${clip(str(item.arguments), 120)})${error ? ` → ${error}` : ""}`,
        failed: !!error || item.status === "failed",
      }
    }
    case "commandExecution":
      return { icon: TerminalIcon, text: `$ ${clip(str(item.command), 160)}`, failed: typeof item.exitCode === "number" && item.exitCode !== 0 }
    case "fileChange": {
      const changes = Array.isArray(item.changes) ? (item.changes as { path?: string }[]) : []
      const paths = changes.map((c) => str(c.path).split("/agent/").pop()).join("、")
      return { icon: FilePenIcon, text: `写文件：${clip(paths, 200)}`, failed: item.status === "failed" }
    }
    case "webSearch":
      return { icon: GlobeIcon, text: `搜索：${str(item.query)}` }
    default:
      return null
  }
}

/** Readable activity of a run, streamed live; the raw events are one click away. */
export function RunLog({ runId }: { runId: string }) {
  const { events, done } = useRunEvents(runId)
  const [raw, setRaw] = useState(false)
  const lines = events.flatMap((e) => {
    const line = describe(e)
    return line ? [{ ...line, ts: e.ts }] : []
  })

  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between">
        <span className="text-xs text-muted-foreground">{done ? `共 ${events.length} 个事件` : "实时…"}</span>
        <Button variant="ghost" size="xs" onClick={() => setRaw((r) => !r)}>
          {raw ? "简洁视图" : "原始事件"}
        </Button>
      </div>
      {raw ? (
        <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 text-[11px] leading-snug">
          {events.map((e) => JSON.stringify(e)).join("\n")}
        </pre>
      ) : (
        <ol className="grid gap-1.5">
          {lines.map((line, i) => {
            const Icon = line.icon
            return (
              <li key={i} className={cn("flex gap-2 text-xs", line.failed ? "text-red-500" : "text-muted-foreground")}>
                <span className="w-14 shrink-0 tabular-nums">{format(new Date(line.ts), "HH:mm:ss")}</span>
                <Icon className="mt-0.5 size-3.5 shrink-0" />
                <span className="min-w-0 break-words">{line.text}</span>
              </li>
            )
          })}
          {!done && !lines.length && <li className="text-xs text-muted-foreground">等待事件…</li>}
        </ol>
      )}
    </div>
  )
}
