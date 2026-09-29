import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { useLists, useUpdateList } from "@/features/lists/api"
import { useSettings, useUpdateSettings } from "@/features/settings/api"
import type { TaskList } from "@/lib/api/types"

type Scope = TaskList["knowledge_scope"]
const SCOPES: { value: Scope; label: string }[] = [
  { value: "work", label: "工作" },
  { value: "personal", label: "个人" },
  { value: "excluded", label: "不纳入" },
]
type TemplateKey = "report_template_personal" | "report_template_work"

function Template({ label, field, value }: { label: string; field: TemplateKey; value: string }) {
  const update = useUpdateSettings()
  const [draft, setDraft] = useState<string | null>(null)
  const text = draft ?? value
  const save = (body: Partial<Record<TemplateKey, string | null>>, done: string) =>
    update.mutate(body, {
      onSuccess: () => {
        setDraft(null)
        toast.success(done)
      },
      onError: (err) => toast.error(err.message),
    })
  return (
    <details className="rounded-lg border px-3 py-2 text-sm">
      <summary className="cursor-pointer font-medium">{label}模板</summary>
      <div className="grid grid-cols-1 gap-2 pt-2">
        <Textarea value={text} onChange={(e) => setDraft(e.target.value)} rows={8} className="font-mono text-xs" />
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="sm" disabled={update.isPending} onClick={() => save({ [field]: null }, "已恢复默认模板")}>
            恢复默认
          </Button>
          <Button size="sm" disabled={draft === null || draft === value || update.isPending} onClick={() => save({ [field]: text }, "模板已保存")}>
            保存
          </Button>
        </div>
      </div>
    </details>
  )
}

/** Settings section: which lists the library-wide agent may read, and the weekly report templates. */
export function KnowledgeSettings() {
  const { data: lists = [] } = useLists()
  const { data: settings } = useSettings()
  const updateList = useUpdateList()

  return (
    <section className="grid grid-cols-1 gap-3">
      <h2 className="text-sm font-medium">总览与周报</h2>
      <p className="text-xs text-muted-foreground">
        全库 Agent 只读取下面标为「工作」或「个人」的清单，用来构建总览和写周报；「不纳入」的清单不会发给 Codex。工作周报只包含「工作」清单。回顾页的统计和你手动让 Agent 完善的任务不受这里影响。
      </p>
      <ul className="grid grid-cols-1 divide-y rounded-lg border">
        {lists.map((list) => (
          <li key={list.id} className="flex items-center gap-2 px-3 py-1.5 text-sm">
            <span className="min-w-0 flex-1 truncate">{list.is_inbox ? "收集箱" : list.name}</span>
            <Select
              value={list.knowledge_scope}
              onValueChange={(value) =>
                updateList.mutate(
                  { id: list.id, body: { knowledge_scope: value as Scope } },
                  { onError: (err) => toast.error(err.message) },
                )
              }
            >
              <SelectTrigger size="sm" className="w-24" aria-label={`${list.name} 的类别`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SCOPES.map((s) => (
                  <SelectItem key={s.value} value={s.value}>
                    {s.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </li>
        ))}
      </ul>
      {settings && (
        <div className="grid grid-cols-1 gap-2">
          <Template label="个人回顾" field="report_template_personal" value={settings.report_template_personal} />
          <Template label="工作周报" field="report_template_work" value={settings.report_template_work} />
        </div>
      )}
    </section>
  )
}
