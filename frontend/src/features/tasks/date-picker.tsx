import { useEffect, useState } from "react"
import { addDays, format, nextMonday } from "date-fns"
import { zhCN } from "react-day-picker/locale"
import { BellIcon, CalendarIcon, RepeatIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { formatDue, isOverdue, taskDue, toDateString } from "@/lib/dates"
import { Button } from "@/components/ui/button"
import { Calendar } from "@/components/ui/calendar"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Switch } from "@/components/ui/switch"
import { RepeatPicker, type RepeatDraft } from "@/features/tasks/repeat-picker"
import type { Task, TaskUpdate } from "@/lib/api/types"

const TIMED_REMINDERS = [
  { minutes: 0, label: "准时" },
  { minutes: 5, label: "提前 5 分钟" },
  { minutes: 30, label: "提前 30 分钟" },
  { minutes: 60, label: "提前 1 小时" },
  { minutes: 1440, label: "提前 1 天" },
]

const ALL_DAY_REMINDERS = [
  { minutes: 0, label: "当天 09:00" },
  { minutes: 1440, label: "提前 1 天 09:00" },
  { minutes: 2880, label: "提前 2 天 09:00" },
  { minutes: 10080, label: "提前 1 周 09:00" },
]

const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone

type Draft = { date: Date | undefined; time: string | null; reminders: number[]; repeat: RepeatDraft }

function draftFrom(task: Task): Draft {
  const due = taskDue(task)
  return {
    date: due?.date,
    time: due && !due.allDay ? format(due.date, "HH:mm") : null,
    reminders: task.reminders.flatMap((r) => (r.offset_minutes != null ? [r.offset_minutes] : [])),
    repeat: { rule: task.repeat_rule, from: task.repeat_from },
  }
}

/** Turn the draft into a PATCH body; always sends both date kinds so the server can clear the other. */
function toPatch(draft: Draft): TaskUpdate {
  const reminders = draft.reminders.map((offset_minutes) => ({ offset_minutes }))
  const repeat = { repeat_rule: draft.repeat.rule, repeat_from: draft.repeat.from }
  if (!draft.date) {
    return {
      is_all_day: false,
      start_date: null,
      due_date: null,
      start_at: null,
      due_at: null,
      reminders: [],
      repeat_rule: null,
    }
  }
  if (draft.time) {
    const [h, m] = draft.time.split(":").map(Number)
    const at = new Date(draft.date)
    at.setHours(h, m, 0, 0)
    return {
      is_all_day: false,
      start_date: null,
      due_date: null,
      start_at: null,
      due_at: at.toISOString(),
      timezone: localTimezone,
      reminders,
      ...repeat,
    }
  }
  return {
    is_all_day: true,
    start_date: null,
    due_date: toDateString(draft.date),
    start_at: null,
    due_at: null,
    reminders,
    ...repeat,
  }
}

type Props = { task: Task; onChange: (patch: TaskUpdate) => void; disabled?: boolean }

export function DatePicker({ task, onChange, disabled }: Props) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<Draft>(() => draftFrom(task))

  useEffect(() => {
    if (open) setDraft(draftFrom(task))
  }, [open, task])

  const due = taskDue(task)
  const options = draft.time ? TIMED_REMINDERS : ALL_DAY_REMINDERS
  const today = new Date()
  const quick = [
    { label: "今天", date: today },
    { label: "明天", date: addDays(today, 1) },
    { label: "下周一", date: nextMonday(today) },
  ]

  const apply = (next: Draft) => {
    onChange(toPatch(next))
    setOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          disabled={disabled}
          className={cn(
            "text-muted-foreground",
            due && (isOverdue(due) && task.status === "open" ? "text-red-500" : "text-blue-500"),
          )}
        >
          <CalendarIcon />
          {due ? formatDue(due) : "日期"}
          {task.reminders.length > 0 && <BellIcon className="size-3" />}
          {task.repeat_rule && <RepeatIcon className="size-3" />}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto p-0">
        <div className="flex gap-1 border-b p-2">
          {quick.map((q) => (
            <Button
              key={q.label}
              variant="ghost"
              size="xs"
              onClick={() => setDraft((d) => ({ ...d, date: q.date }))}
            >
              {q.label}
            </Button>
          ))}
        </div>
        <Calendar
          mode="single"
          locale={zhCN}
          selected={draft.date}
          defaultMonth={draft.date}
          onSelect={(date) => setDraft((d) => ({ ...d, date }))}
        />
        <div className="grid gap-3 border-t p-3">
          <div className="flex items-center justify-between gap-3">
            <Label htmlFor="due-time" className="font-normal">
              时间
            </Label>
            <div className="flex items-center gap-2">
              {draft.time !== null && (
                <Input
                  id="due-time"
                  type="time"
                  value={draft.time}
                  onChange={(e) => setDraft((d) => ({ ...d, time: e.target.value || "09:00" }))}
                  className="h-7 w-28"
                />
              )}
              <Switch
                checked={draft.time !== null}
                onCheckedChange={(on) => setDraft((d) => ({ ...d, time: on ? "09:00" : null, reminders: [] }))}
              />
            </div>
          </div>
          {draft.date && (
            <RepeatPicker
              date={draft.date}
              value={draft.repeat}
              onChange={(repeat) => setDraft((d) => ({ ...d, repeat }))}
            />
          )}
          <div className="grid gap-2">
            <span className="text-sm">提醒</span>
            {options.map((o) => (
              <label key={o.minutes} className="flex items-center gap-2 text-sm">
                <Checkbox
                  checked={draft.reminders.includes(o.minutes)}
                  onCheckedChange={(checked) =>
                    setDraft((d) => ({
                      ...d,
                      reminders: checked
                        ? [...d.reminders, o.minutes]
                        : d.reminders.filter((m) => m !== o.minutes),
                    }))
                  }
                />
                {o.label}
              </label>
            ))}
          </div>
        </div>
        <div className="flex justify-between gap-2 border-t p-2">
          <Button variant="ghost" size="sm" onClick={() => apply({ date: undefined, time: null, reminders: [], repeat: { rule: null, from: "due" } })}>
            清除
          </Button>
          <Button size="sm" disabled={!draft.date} onClick={() => apply(draft)}>
            确定
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

