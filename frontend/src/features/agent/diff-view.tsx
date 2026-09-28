import { useMemo, useState } from "react"
import { ChevronRightIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import type { RunDiff } from "@/features/agent/api"

const STATUS: Record<RunDiff["files"][number]["status"], { label: string; className: string }> = {
  added: { label: "新增", className: "text-emerald-600 dark:text-emerald-400" },
  modified: { label: "修改", className: "text-amber-600 dark:text-amber-400" },
  deleted: { label: "删除", className: "text-red-500" },
  renamed: { label: "重命名", className: "text-blue-500" },
}

const LINE_LIMIT = 300

/** Split a unified patch into per-file chunks keyed by the new path. */
function splitPatch(patch: string): Map<string, string[]> {
  const chunks = new Map<string, string[]>()
  let current: string[] | null = null
  for (const line of patch.split("\n")) {
    const header = /^diff --git a\/(.*) b\/(.*)$/.exec(line)
    if (header) {
      current = []
      chunks.set(header[2], current)
      continue
    }
    // Skip git's metadata lines; keep hunks.
    if (!current || /^(index |--- |\+\+\+ |new file mode|deleted file mode|similarity index|rename (from|to) )/.test(line)) continue
    current.push(line)
  }
  return chunks
}

function lineClass(line: string) {
  if (line.startsWith("+")) return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
  if (line.startsWith("-")) return "bg-red-500/10 text-red-700 dark:text-red-300"
  if (line.startsWith("@@")) return "text-blue-500"
  return "text-muted-foreground"
}

function FileDiff({ lines }: { lines: string[] }) {
  const [all, setAll] = useState(false)
  const shown = all ? lines : lines.slice(0, LINE_LIMIT)
  return (
    <div className="rounded-md bg-muted/50">
      <pre className="py-1 font-mono text-[11px] leading-snug">
        {shown.map((line, i) => (
          <div key={i} className={cn("px-2 break-all whitespace-pre-wrap", lineClass(line))}>
            {line || " "}
          </div>
        ))}
      </pre>
      {lines.length > LINE_LIMIT && !all && (
        <Button variant="ghost" size="xs" className="m-1" onClick={() => setAll(true)}>
          显示全部 {lines.length} 行
        </Button>
      )}
    </div>
  )
}

/** Changed files of a run with expandable per-file patches. */
export function DiffView({ diff }: { diff: RunDiff }) {
  const chunks = useMemo(() => splitPatch(diff.patch), [diff.patch])
  const [open, setOpen] = useState<Set<string>>(() => new Set(diff.files.length === 1 ? [diff.files[0].path] : []))
  if (!diff.files.length) return <p className="text-xs text-muted-foreground">这次运行没有改动文件。</p>

  return (
    <div className="grid grid-cols-1 gap-1">
      {diff.files.map((file) => {
        const expanded = open.has(file.path)
        const lines = chunks.get(file.path)
        const status = STATUS[file.status]
        return (
          <div key={file.path} className="grid grid-cols-1 gap-1">
            <button
              type="button"
              onClick={() =>
                setOpen((prev) => {
                  const next = new Set(prev)
                  if (expanded) next.delete(file.path)
                  else next.add(file.path)
                  return next
                })
              }
              className="flex items-center gap-1.5 rounded-md px-1 py-0.5 text-left text-xs hover:bg-accent"
            >
              <ChevronRightIcon className={cn("size-3.5 shrink-0 transition-transform", expanded && "rotate-90")} />
              <span className={cn("shrink-0", status.className)}>{status.label}</span>
              <span className="min-w-0 truncate font-mono" title={file.old_path ? `${file.old_path} → ${file.path}` : file.path}>
                {file.path}
              </span>
              <span className="ml-auto shrink-0 tabular-nums">
                {file.binary ? (
                  <span className="text-muted-foreground">二进制</span>
                ) : (
                  <>
                    <span className="text-emerald-600 dark:text-emerald-400">+{file.additions}</span>{" "}
                    <span className="text-red-500">−{file.deletions}</span>
                  </>
                )}
              </span>
            </button>
            {expanded &&
              (lines?.length ? (
                <FileDiff lines={lines} />
              ) : (
                <p className="pl-6 text-xs text-muted-foreground">
                  {file.binary ? "二进制文件，不显示内容" : diff.truncated ? "改动太大，已截断" : "没有文本改动"}
                </p>
              ))}
          </div>
        )
      })}
      {diff.truncated && <p className="text-xs text-muted-foreground">改动内容过大，只显示了一部分。</p>}
    </div>
  )
}
