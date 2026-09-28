import { useState } from "react"
import { format } from "date-fns"
import { toast } from "sonner"
import { CopyIcon, FileTextIcon, LoaderCircleIcon, RotateCwIcon } from "lucide-react"

import { Markdown } from "@/components/markdown"
import { Button } from "@/components/ui/button"
import { isActive } from "@/features/agent/api"
import { REPORT_LABELS, useCreateReport, useWeekReports, type ReportKind } from "@/features/knowledge/api"

const KINDS: ReportKind[] = ["personal", "work"]

/** The week's two AI reports: generate on demand, read, copy (§8.8). */
export function WeekReports({ start, disabled }: { start: Date; disabled?: boolean }) {
  const { data } = useWeekReports(start)
  const create = useCreateReport()
  const reports = data?.reports ?? []
  const running = new Set(
    (data?.runs ?? []).filter(isActive).map((run) => (run.message === "work" ? "work" : "personal") as ReportKind),
  )
  const available = KINDS.filter((k) => running.has(k) || reports.some((r) => r.kind === k))
  const [tab, setTab] = useState<ReportKind | null>(null)
  const shown = tab && available.includes(tab) ? tab : available[0]
  const report = reports.find((r) => r.kind === shown)

  const generate = (kind: ReportKind) =>
    create.mutate(
      { kind, start },
      { onSuccess: () => setTab(kind), onError: (err) => toast.error(err.message) },
    )

  return (
    <section className="grid grid-cols-1 gap-2 rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-center gap-2">
        <FileTextIcon className="size-4 text-muted-foreground" />
        <h2 className="text-sm font-medium">周报</h2>
        {available.length > 0 && (
          <div className="flex gap-1" role="tablist">
            {available.map((k) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={k === shown}
                onClick={() => setTab(k)}
                className="rounded-md px-2 py-0.5 text-xs text-muted-foreground aria-selected:bg-muted aria-selected:text-foreground"
              >
                {REPORT_LABELS[k]}
              </button>
            ))}
          </div>
        )}
        <div className="ml-auto flex flex-wrap gap-1">
          {KINDS.filter((k) => !available.includes(k)).map((k) => (
            <Button key={k} variant="outline" size="sm" disabled={disabled || create.isPending} onClick={() => generate(k)}>
              生成{REPORT_LABELS[k]}
            </Button>
          ))}
        </div>
      </div>
      {available.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          由 Agent 读这一周的记录来写，大约一两分钟。个人回顾包含「工作」和「个人」清单，工作周报只包含「工作」清单；格式在设置里改。
        </p>
      ) : shown && running.has(shown) ? (
        <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
          <LoaderCircleIcon className="size-4 animate-spin" />
          正在生成{REPORT_LABELS[shown]}…
        </div>
      ) : report ? (
        <div className="grid grid-cols-1 gap-2">
          <Markdown className="text-sm">{report.markdown}</Markdown>
          <div className="flex items-center gap-1 border-t pt-2">
            <span className="text-xs text-muted-foreground">生成于 {format(new Date(report.generated_at), "M月d日 HH:mm")}</span>
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() =>
                navigator.clipboard.writeText(report.markdown).then(
                  () => toast.success("已复制"),
                  () => toast.error("复制失败"),
                )
              }
            >
              <CopyIcon />
              复制
            </Button>
            <Button variant="ghost" size="sm" disabled={disabled || create.isPending} onClick={() => generate(report.kind)}>
              <RotateCwIcon />
              重新生成
            </Button>
          </div>
        </div>
      ) : null}
    </section>
  )
}
