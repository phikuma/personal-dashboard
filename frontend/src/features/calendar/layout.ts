import {
  addDays,
  addMinutes,
  differenceInCalendarDays,
  isAfter,
  isBefore,
  parseISO,
  startOfDay,
  startOfMonth,
  startOfWeek,
} from "date-fns"

import { toDateString } from "@/lib/dates"
import type { Task, TaskUpdate } from "@/lib/api/types"
import type { CalendarEntry } from "@/features/calendar/api"

const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone
export const WEEKDAY_NAMES = ["一", "二", "三", "四", "五", "六", "日"]
/** Pixel height of one hour in the week view's time grid. */
export const HOUR = 48
export const timeColumnId = (day: Date) => `time-col-${day.getTime()}`

export type DropTarget = { type: "day" | "allday" | "time"; day: Date }

/** The 42 days (6 Monday-first weeks) shown for `month`. */
export function monthDays(month: Date): Date[] {
  const start = startOfWeek(startOfMonth(month), { weekStartsOn: 1 })
  return Array.from({ length: 42 }, (_, i) => addDays(start, i))
}

/** A timed task with only one of start/due is drawn this long (same rule as the ICS feed). */
export const DEFAULT_MINUTES = 30

export type Placed = {
  key: string
  task: Task
  projected: boolean
  allDay: boolean
  /** Inclusive local days the entry covers. */
  startDay: Date
  endDay: Date
  /** Timed entries only. */
  start: Date | null
  end: Date | null
}

export function place(entry: CalendarEntry): Placed | null {
  const t = entry.task
  const base = { task: t, projected: entry.projected }
  if (t.is_all_day) {
    const s = t.start_date ?? t.due_date
    const e = t.due_date ?? t.start_date
    if (!s || !e) return null
    return { ...base, key: `${t.id}:${s}`, allDay: true, startDay: parseISO(s), endDay: parseISO(e), start: null, end: null }
  }
  const s = t.start_at ?? t.due_at
  if (!s) return null
  const start = new Date(s)
  const end = t.start_at && t.due_at ? new Date(t.due_at) : addMinutes(start, DEFAULT_MINUTES)
  // An event ending exactly at midnight doesn't occupy the next day.
  const last = addMinutes(end, -1)
  return {
    ...base,
    key: `${t.id}:${s}`,
    allDay: false,
    startDay: startOfDay(start),
    endDay: startOfDay(isBefore(last, start) ? start : last),
    start,
    end,
  }
}

export const covers = (p: Placed, day: Date) => !isBefore(day, p.startDay) && !isAfter(day, p.endDay)
export const multiDay = (p: Placed) => p.startDay.getTime() !== p.endDay.getTime()

/** All-day first, then by start time, then priority. */
export function comparePlaced(a: Placed, b: Placed) {
  if (a.allDay !== b.allDay) return a.allDay ? -1 : 1
  const time = (a.start?.getTime() ?? a.startDay.getTime()) - (b.start?.getTime() ?? b.startDay.getTime())
  return time || b.task.priority - a.task.priority || a.task.title.localeCompare(b.task.title)
}

/** Move a task by whole days, keeping its local times and duration. */
export function shiftPatch(task: Task, days: number): TaskUpdate {
  if (task.is_all_day) {
    const shift = (d: string | null) => (d ? toDateString(addDays(parseISO(d), days)) : null)
    return { start_date: shift(task.start_date), due_date: shift(task.due_date) }
  }
  const shift = (d: string | null) => (d ? addDays(new Date(d), days).toISOString() : null)
  return { start_at: shift(task.start_at), due_at: shift(task.due_at) }
}

/** Put a task at a time slot, keeping the duration of timed tasks. All-day tasks become timed. */
export function timedPatch(task: Task, at: Date): TaskUpdate {
  if (task.is_all_day) {
    return { is_all_day: false, start_date: null, due_date: null, start_at: null, due_at: at.toISOString(), timezone: localTimezone }
  }
  if (task.start_at && task.due_at) {
    const minutes = (new Date(task.due_at).getTime() - new Date(task.start_at).getTime()) / 60000
    return { start_at: at.toISOString(), due_at: addMinutes(at, minutes).toISOString() }
  }
  return task.due_at ? { due_at: at.toISOString() } : { start_at: at.toISOString() }
}

/** Make a task all-day on `day` (or shift an all-day task there). */
export function allDayPatch(task: Task, day: Date, fromDay: Date): TaskUpdate {
  if (task.is_all_day) return shiftPatch(task, differenceInCalendarDays(day, fromDay))
  return { is_all_day: true, start_at: null, due_at: null, start_date: null, due_date: toDateString(day) }
}

/** Side-by-side columns for overlapping timed events of one day: key → [lane, lanes in its cluster]. */
export function lanes(events: Placed[]): Map<string, [number, number]> {
  const sorted = [...events].sort((a, b) => a.start!.getTime() - b.start!.getTime())
  const result = new Map<string, [number, number]>()
  let cluster: Placed[] = []
  let laneEnds: number[] = []
  let clusterEnd = -Infinity
  const flush = () => {
    for (const p of cluster) result.set(p.key, [result.get(p.key)![0], laneEnds.length])
    cluster = []
    laneEnds = []
  }
  for (const p of sorted) {
    const start = p.start!.getTime()
    const end = Math.max(p.end!.getTime(), start + 15 * 60000)
    if (start >= clusterEnd) flush()
    let lane = laneEnds.findIndex((e) => e <= start)
    if (lane === -1) lane = laneEnds.push(end) - 1
    else laneEnds[lane] = end
    result.set(p.key, [lane, 0])
    cluster.push(p)
    clusterEnd = Math.max(clusterEnd, end)
  }
  flush()
  return result
}
