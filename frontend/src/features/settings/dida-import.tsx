import { useRef, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { UploadIcon } from "lucide-react"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Result = components["schemas"]["DidaImportResult"]

function importDida({ file, dryRun }: { file: File; dryRun: boolean }) {
  const form = new FormData()
  form.append("file", file)
  return unwrap(
    api.POST("/api/v1/import/dida", {
      params: { query: { dry_run: dryRun } },
      // openapi-fetch sends FormData as multipart; the generated type only knows the field names.
      body: form as unknown as components["schemas"]["Body_import_dida"],
    }),
  )
}

function Summary({ r }: { r: Result }) {
  const statuses = [
    r.open && `${r.open} 个未完成`,
    r.done && `${r.done} 个已完成`,
    r.wont_do && `${r.wont_do} 个已放弃`,
  ].filter(Boolean)
  const extras = [r.subtasks && `${r.subtasks} 个子任务`, r.notes && `${r.notes} 条笔记（按普通任务导入）`].filter(Boolean)
  const created = [
    r.new_sections && `${r.new_sections} 个分组`,
    r.new_tags.length && `${r.new_tags.length} 个标签（${r.new_tags.map((t) => `#${t}`).join(" ")}）`,
  ].filter(Boolean)
  return (
    <div className="grid gap-3 text-sm">
      {r.tasks > 0 ? (
        <p>
          {r.tasks} 个任务：{statuses.join("、")}
          {extras.length > 0 && `；其中 ${extras.join("、")}`}。
        </p>
      ) : (
        <p>没有需要导入的新任务。</p>
      )}
      {r.lists.length > 0 && (
        <ul className="divide-y rounded-md border">
          {r.lists.map((l) => (
            <li key={l.name} className="flex items-center gap-2 px-3 py-1.5">
              <span className="min-w-0 flex-1 truncate">{l.name}</span>
              {l.created && <span className="rounded bg-muted px-1.5 text-xs text-muted-foreground">新建</span>}
              <span className="text-xs text-muted-foreground tabular-nums">{l.tasks} 个任务</span>
            </li>
          ))}
        </ul>
      )}
      <ul className="grid gap-1 text-xs text-muted-foreground">
        {created.length > 0 && <li>另外新建 {created.join("、")}。</li>}
        {r.reminders + r.repeats > 0 && (
          <li>
            {[r.reminders && `${r.reminders} 个提醒`, r.repeats && `${r.repeats} 个重复规则`].filter(Boolean).join("、")}
            一起导入；已经过去的提醒不会再推送。
          </li>
        )}
        {r.skipped > 0 && <li>{r.skipped} 个任务之前已经导入过，会跳过。</li>}
        {r.attachments > 0 && <li>{r.attachments} 个附件只保留文件名：嘀嗒的导出里不含附件本身。</li>}
        {r.warnings.map((w) => (
          <li key={w} className="text-amber-600 dark:text-amber-500">
            {w}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Settings section: bring tasks over from a Dida / TickTick backup CSV, previewed first. */
export function DidaImport() {
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const preview = useMutation({ mutationFn: importDida })
  const commit = useMutation({ mutationFn: importDida })
  const onError = (err: Error) => toast.error(err.message)

  const close = () => {
    setFile(null)
    preview.reset()
  }

  return (
    <section className="grid gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">从嘀嗒清单导入</h2>
        <Button variant="ghost" size="sm" disabled={preview.isPending} onClick={() => input.current?.click()}>
          <UploadIcon />
          {preview.isPending ? "读取中…" : "选择 CSV"}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        上传嘀嗒清单或 TickTick 导出的备份 CSV，先预览再导入。清单、看板分组、子任务、标签、提醒都会带过来；同一份备份导入两次不会重复。
      </p>
      <input
        ref={input}
        type="file"
        accept=".csv,text/csv"
        hidden
        onChange={(e) => {
          const picked = e.target.files?.[0]
          e.target.value = ""
          if (!picked) return
          setFile(picked)
          preview.mutate({ file: picked, dryRun: true }, { onError: (err) => (onError(err), setFile(null)) })
        }}
      />
      <Dialog open={!!file && !!preview.data} onOpenChange={(open) => !open && close()}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>导入嘀嗒清单</DialogTitle>
            <DialogDescription className="truncate">{file?.name}</DialogDescription>
          </DialogHeader>
          {preview.data && <Summary r={preview.data} />}
          <DialogFooter>
            <Button variant="ghost" onClick={close}>
              取消
            </Button>
            <Button
              disabled={!preview.data?.tasks || commit.isPending}
              onClick={() =>
                file &&
                commit.mutate(
                  { file, dryRun: false },
                  {
                    onSuccess: (r) => {
                      toast.success(`已导入 ${r.tasks} 个任务`)
                      void qc.invalidateQueries()
                      close()
                    },
                    onError,
                  },
                )
              }
            >
              {commit.isPending ? "导入中…" : `导入 ${preview.data?.tasks ?? 0} 个任务`}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
