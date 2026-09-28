import {
  differenceInCalendarDays,
  format,
  isThisYear,
  isToday,
  isTomorrow,
  isYesterday,
  parseISO,
} from "date-fns"
import { zhCN } from "date-fns/locale"

export type TaskDateFields = {
  is_all_day: boolean
  start_date?: string | null
  due_date?: string | null
  start_at?: string | null
  due_at?: string | null
}

export type Due = { date: Date; allDay: boolean }

/** The date a task is "due" for display: due first, falling back to start. */
export function taskDue(task: TaskDateFields): Due | null {
  if (task.is_all_day) {
    const d = task.due_date ?? task.start_date
    return d ? { date: parseISO(d), allDay: true } : null
  }
  const d = task.due_at ?? task.start_at
  return d ? { date: new Date(d), allDay: false } : null
}

export function dayLabel(date: Date): string {
  if (isToday(date)) return "今天"
  if (isTomorrow(date)) return "明天"
  if (isYesterday(date)) return "昨天"
  const diff = differenceInCalendarDays(date, new Date())
  if (diff > 0 && diff < 7) return format(date, "EEEE", { locale: zhCN })
  return format(date, isThisYear(date) ? "M月d日" : "yyyy年M月d日")
}

export function formatDue(due: Due): string {
  const label = dayLabel(due.date)
  return due.allDay ? label : `${label} ${format(due.date, "HH:mm")}`
}

export function isOverdue(due: Due): boolean {
  if (due.allDay) return differenceInCalendarDays(due.date, new Date()) < 0
  return due.date.getTime() < Date.now()
}

/** "YYYY-MM-DD" in local time. */
export function toDateString(date: Date): string {
  return format(date, "yyyy-MM-dd")
}
