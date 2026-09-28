import { useEffect, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { useSettings, useTestBark, useUpdateSettings } from "@/features/settings/api"

const TIMEZONES = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : []

export function SettingsPage() {
  const { data: settings } = useSettings()
  const updateSettings = useUpdateSettings()
  const testBark = useTestBark()
  const [timezone, setTimezone] = useState("")
  const [barkUrl, setBarkUrl] = useState("")

  useEffect(() => {
    if (!settings) return
    setTimezone(settings.timezone)
    setBarkUrl(settings.bark_url ?? "")
  }, [settings])

  const dirty = !!settings && (timezone !== settings.timezone || barkUrl !== (settings.bark_url ?? ""))

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-2 px-3">
        <SidebarTrigger />
        <h1 className="text-base font-semibold">设置</h1>
      </header>
      <div className="flex-1 overflow-y-auto">
        <form
          className="mx-auto grid max-w-xl gap-6 px-4 py-4 sm:px-6"
          onSubmit={(e) => {
            e.preventDefault()
            updateSettings.mutate(
              { timezone, bark_url: barkUrl.trim() || null },
              {
                onSuccess: () => toast.success("已保存"),
                onError: (err) => toast.error(err.message),
              },
            )
          }}
        >
          <section className="grid gap-2">
            <Label htmlFor="timezone">时区</Label>
            <Input id="timezone" list="timezones" value={timezone} onChange={(e) => setTimezone(e.target.value)} />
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
                value={barkUrl}
                onChange={(e) => setBarkUrl(e.target.value)}
              />
              <Button
                type="button"
                variant="outline"
                disabled={!settings?.bark_url || dirty || testBark.isPending}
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
            <p className="text-xs text-muted-foreground">任务提醒通过 Bark 推送到 iPhone。保存后可以发一条测试推送。</p>
          </section>

          <div>
            <Button type="submit" disabled={!dirty || updateSettings.isPending}>
              保存
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}
