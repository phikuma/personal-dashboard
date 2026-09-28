import { useEffect, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { Switch } from "@/components/ui/switch"
import { AgentSettings } from "@/features/agent/agent-settings"
import { useSettings, useTestBark, useUpdateSettings } from "@/features/settings/api"
import { DidaImport } from "@/features/settings/dida-import"
import { IcsFeeds } from "@/features/settings/ics-feeds"
import { KnowledgeSettings } from "@/features/settings/knowledge-settings"
import type { Settings, SettingsUpdate } from "@/lib/api/types"

const TIMEZONES = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : []

type Draft = {
  timezone: string
  bark_url: string
  pomo_focus_minutes: number
  pomo_short_break_minutes: number
  pomo_long_break_minutes: number
  pomo_long_break_interval: number
  pomo_auto_start_next: boolean
}

const toDraft = (s: Settings): Draft => ({
  timezone: s.timezone,
  bark_url: s.bark_url ?? "",
  pomo_focus_minutes: s.pomo_focus_minutes,
  pomo_short_break_minutes: s.pomo_short_break_minutes,
  pomo_long_break_minutes: s.pomo_long_break_minutes,
  pomo_long_break_interval: s.pomo_long_break_interval,
  pomo_auto_start_next: s.pomo_auto_start_next,
})

const POMO_FIELDS: { key: keyof Draft; label: string; unit: string; max: number }[] = [
  { key: "pomo_focus_minutes", label: "专注时长", unit: "分钟", max: 180 },
  { key: "pomo_short_break_minutes", label: "短休息", unit: "分钟", max: 60 },
  { key: "pomo_long_break_minutes", label: "长休息", unit: "分钟", max: 120 },
  { key: "pomo_long_break_interval", label: "长休息间隔", unit: "个番茄", max: 12 },
]

export function SettingsPage() {
  const { data: settings } = useSettings()
  const updateSettings = useUpdateSettings()
  const testBark = useTestBark()
  const [draft, setDraft] = useState<Draft | null>(null)

  useEffect(() => {
    if (settings) setDraft(toDraft(settings))
  }, [settings])

  if (!settings || !draft) return null
  const saved = toDraft(settings)
  const dirty = JSON.stringify(saved) !== JSON.stringify(draft)
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft({ ...draft, [key]: value })

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-2 px-3">
        <SidebarTrigger />
        <h1 className="text-base font-semibold">设置</h1>
      </header>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-xl gap-8 px-4 py-4 pb-24 sm:px-6">
          <form
            className="grid gap-8"
            onSubmit={(e) => {
              e.preventDefault()
              const body: SettingsUpdate = { ...draft, bark_url: draft.bark_url.trim() || null }
              updateSettings.mutate(body, {
                onSuccess: () => toast.success("已保存"),
                onError: (err) => toast.error(err.message),
              })
            }}
          >
            <section className="grid gap-2">
              <Label htmlFor="timezone">时区</Label>
              <Input id="timezone" list="timezones" value={draft.timezone} onChange={(e) => set("timezone", e.target.value)} />
              <datalist id="timezones">
                {TIMEZONES.map((tz) => (
                  <option key={tz} value={tz} />
                ))}
              </datalist>
              <p className="text-xs text-muted-foreground">「今天」「明天」的划分和全天任务的提醒时间都按这个时区计算。</p>
            </section>

            <section className="grid gap-2">
              <Label htmlFor="bark-url">Bark 推送地址</Label>
              <div className="flex gap-2">
                <Input
                  id="bark-url"
                  placeholder="https://api.day.app/你的key"
                  value={draft.bark_url}
                  onChange={(e) => set("bark_url", e.target.value)}
                />
                <Button
                  type="button"
                  variant="outline"
                  disabled={!settings.bark_url || dirty || testBark.isPending}
                  onClick={() =>
                    testBark.mutate(undefined, {
                      onSuccess: () => toast.success("测试推送已发送"),
                      onError: (err) => toast.error(err.message),
                    })
                  }
                >
                  测试
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">任务提醒和番茄钟到点都通过 Bark 推送到 iPhone。保存后可以发一条测试推送。</p>
            </section>

            <section className="grid gap-3">
              <h2 className="text-sm font-medium">番茄钟</h2>
              <div className="grid grid-cols-2 gap-3">
                {POMO_FIELDS.map((f) => (
                  <div key={f.key} className="grid gap-1.5">
                    <Label htmlFor={f.key} className="text-xs font-normal text-muted-foreground">
                      {f.label}（{f.unit}）
                    </Label>
                    <Input
                      id={f.key}
                      type="number"
                      min={1}
                      max={f.max}
                      value={draft[f.key] as number}
                      onChange={(e) => set(f.key, Math.max(1, Math.min(f.max, Number(e.target.value) || 1)))}
                    />
                  </div>
                ))}
              </div>
              <label className="flex items-center justify-between gap-3 text-sm">
                休息结束后自动开始下一个番茄
                <Switch checked={draft.pomo_auto_start_next} onCheckedChange={(v) => set("pomo_auto_start_next", v)} />
              </label>
            </section>

            <div>
              <Button type="submit" disabled={!dirty || updateSettings.isPending}>
                保存
              </Button>
            </div>
          </form>

          <IcsFeeds />
          <AgentSettings />
          <KnowledgeSettings />
          <DidaImport />
        </div>
      </div>
    </div>
  )
}
