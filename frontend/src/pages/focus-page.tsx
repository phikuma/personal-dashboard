import { useState } from "react"
import { format } from "date-fns"
import { CheckIcon, ListTodoIcon, PauseIcon, PlayIcon, SkipForwardIcon, SquareIcon, XIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Button } from "@/components/ui/button"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useFocusActions, useFocusSessions, useFocusStats, type FocusMode } from "@/features/focus/api"
import { PHASE_LABELS, formatClock, formatDuration, useFocusClock } from "@/features/focus/use-focus-clock"
import { useSettings } from "@/features/settings/api"
import { useTasks } from "@/features/tasks/api"

function Ring({ progress, children, muted }: { progress: number; children: React.ReactNode; muted?: boolean }) {
  const r = 120
  const c = 2 * Math.PI * r
  return (
    <div className="relative size-72 sm:size-80">
      <svg viewBox="0 0 260 260" className="size-full -rotate-90">
        <circle cx="130" cy="130" r={r} fill="none" strokeWidth="6" className="stroke-muted" />
        <circle
          cx="130"
          cy="130"
          r={r}
          fill="none"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - progress)}
          className={cn("transition-[stroke-dashoffset] duration-1000 ease-linear", muted ? "stroke-emerald-500" : "stroke-primary")}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center gap-2">{children}</div>
    </div>
  )
}

/** Pick the task to focus on: today's tasks by default, search across everything. */
type Picked = { id: string; title: string } | null

function TaskPicker({ value, onChange, disabled }: { value: Picked; onChange: (task: Picked) => void; disabled?: boolean }) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState("")
  const { data: today = [] } = useTasks({ kind: "view", view: "today" }, "open", open && !search)
  const { data: found = [] } = useTasks({ kind: "view", view: "next7" }, "open", open && !!search)
  const candidates = (search ? found : today).filter((t) => t.title.toLowerCase().includes(search.toLowerCase()))

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" disabled={disabled} className="max-w-72 text-muted-foreground">
          <ListTodoIcon />
          <span className="truncate">{value?.title ?? "选择任务（可选）"}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-72 p-0">
        <Command shouldFilter={false}>
          <CommandInput placeholder="搜索今天和最近 7 天的任务" value={search} onValueChange={setSearch} />
          <CommandList>
            <CommandEmpty>没有匹配的任务</CommandEmpty>
            <CommandGroup>
              {value && (
                <CommandItem onSelect={() => (onChange(null), setOpen(false))}>
                  <XIcon />
                  不关联任务
                </CommandItem>
              )}
              {candidates.map((t) => (
                <CommandItem key={t.id} value={t.id} onSelect={() => (onChange({ id: t.id, title: t.title }), setOpen(false))}>
                  <span className="truncate">{t.title}</span>
                  {value?.id === t.id && <CheckIcon className="ml-auto" />}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

export function FocusPage() {
  const { timer, active, paused, display, progress } = useFocusClock()
  const { start, act } = useFocusActions()
  const { data: stats } = useFocusStats()
  const { data: sessions = [] } = useFocusSessions()
  const [mode, setMode] = useState<FocusMode>("pomodoro")
  const [picked, setPicked] = useState<Picked>(null)
  const { data: settings } = useSettings()
  const [confirmStop, setConfirmStop] = useState(false)

  const phase = timer?.phase ?? "idle"
  const inBreak = phase === "short_break" || phase === "long_break"
  const stopwatch = active && timer?.mode === "stopwatch"
  const busy = start.isPending || act.isPending
  const current: Picked = active
    ? timer?.task_id
      ? { id: timer.task_id, title: timer.task_title ?? "" }
      : null
    : picked
  const idleDisplay = mode === "pomodoro" ? (settings?.pomo_focus_minutes ?? 25) * 60 : 0

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-2 px-3">
        <SidebarTrigger />
        <h1 className="text-base font-semibold">番茄专注</h1>
      </header>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col items-center gap-6 px-4 pt-4 pb-24">
          {!active && (
            <ToggleGroup type="single" variant="outline" size="sm" value={mode} onValueChange={(v) => v && setMode(v as FocusMode)}>
              <ToggleGroupItem value="pomodoro">番茄</ToggleGroupItem>
              <ToggleGroupItem value="stopwatch">正计时</ToggleGroupItem>
            </ToggleGroup>
          )}

          {/* Remount per phase so the ring doesn't animate backwards when a new phase starts. */}
          <Ring key={`${phase}-${timer?.started_at}`} progress={progress} muted={inBreak}>
            <span className="text-sm text-muted-foreground">{paused ? "已暂停" : PHASE_LABELS[phase]}</span>
            <span className="text-6xl font-light tabular-nums">
              {formatClock(active ? display : idleDisplay)}
            </span>
            {!!timer?.cycle && <span className="text-xs text-muted-foreground">已完成 {timer.cycle} 个番茄</span>}
          </Ring>

          <TaskPicker value={current} disabled={active} onChange={setPicked} />

          <div className="flex items-center gap-3">
            {!active || inBreak ? (
              <Button size="lg" disabled={busy} onClick={() => start.mutate({ mode: inBreak ? "pomodoro" : mode, task_id: current?.id ?? null })}>
                <PlayIcon />
                {inBreak ? "开始下一个番茄" : "开始专注"}
              </Button>
            ) : paused ? (
              <Button size="lg" disabled={busy} onClick={() => act.mutate("resume")}>
                <PlayIcon />
                继续
              </Button>
            ) : (
              <Button size="lg" variant="secondary" disabled={busy} onClick={() => act.mutate("pause")}>
                <PauseIcon />
                暂停
              </Button>
            )}
            {active && !inBreak && (
              <Button
                size="lg"
                variant="outline"
                disabled={busy}
                onClick={() => (stopwatch ? act.mutate("stop") : setConfirmStop(true))}
              >
                <SquareIcon />
                {stopwatch ? "结束" : "放弃"}
              </Button>
            )}
            {inBreak && (
              <Button size="lg" variant="outline" disabled={busy} onClick={() => act.mutate("skip")}>
                <SkipForwardIcon />
                跳过休息
              </Button>
            )}
          </div>

          <div className="grid w-full max-w-md grid-cols-2 gap-3 pt-4">
            <div className="rounded-xl bg-muted/60 p-4">
              <div className="text-xs text-muted-foreground">今日番茄</div>
              <div className="pt-1 text-2xl font-semibold tabular-nums">{stats?.today_pomos ?? 0}</div>
            </div>
            <div className="rounded-xl bg-muted/60 p-4">
              <div className="text-xs text-muted-foreground">今日专注</div>
              <div className="pt-1 text-2xl font-semibold">{formatDuration(stats?.today_focus_seconds ?? 0)}</div>
            </div>
          </div>

          {sessions.length > 0 && (
            <section className="w-full max-w-md">
              <h2 className="px-1 pb-2 text-xs font-medium text-muted-foreground">最近记录</h2>
              <ul className="divide-y rounded-xl border">
                {sessions.map((s) => (
                  <li key={s.id} className={cn("flex items-center gap-3 px-3 py-2 text-sm", s.status === "abandoned" && "text-muted-foreground")}>
                    <span className="w-24 shrink-0 text-xs text-muted-foreground tabular-nums">
                      {format(new Date(s.started_at), "M/d HH:mm")}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{s.task_title ?? (s.mode === "pomodoro" ? "番茄" : "正计时")}</span>
                    <span className="shrink-0 text-xs">
                      {s.status === "abandoned" ? "已放弃 · " : ""}
                      {formatDuration(s.focus_seconds)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
      <ConfirmDialog
        open={confirmStop}
        onOpenChange={setConfirmStop}
        title="放弃这个番茄？"
        description="专注超过 1 分钟会记为「已放弃」，不计入番茄数。"
        confirmLabel="放弃"
        onConfirm={() => act.mutate("stop")}
      />
    </div>
  )
}
