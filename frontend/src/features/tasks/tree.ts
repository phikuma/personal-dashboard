import { differenceInCalendarDays, format } from "date-fns"

import { dayLabel, taskDue } from "@/lib/dates"
import type { Task } from "@/lib/api/types"

export const bySortKey = (a: Task, b: Task) => (a.sort_key < b.sort_key ? -1 : a.sort_key > b.sort_key ? 1 : 0)

export type TaskTree = { roots: Task[]; children: Map<string, Task[]> }

/**
 * Build a parent → children index from a flat task array. A task whose parent is not
 * in the array (e.g. a subtask due today whose parent isn't) is treated as a root.
 */
export function buildTree(tasks: Task[], sortRoots = true): TaskTree {
  const ids = new Set(tasks.map((t) => t.id))
  const children = new Map<string, Task[]>()
  const roots: Task[] = []
  for (const t of tasks) {
    if (t.parent_id && ids.has(t.parent_id)) {
      const list = children.get(t.parent_id) ?? []
      list.push(t)
      children.set(t.parent_id, list)
    } else {
      roots.push(t)
    }
  }
  for (const list of children.values()) list.sort(bySortKey)
  if (sortRoots) roots.sort(bySortKey)
  return { roots, children }
}

export type DateGroup = { key: string; label: string; tasks: Task[] }

/** Group tasks for date-based views: overdue first, then one group per day. */
export function groupByDue(tasks: Task[]): DateGroup[] {
  const groups = new Map<string, DateGroup>()
  for (const task of tasks) {
    const due = taskDue(task)
    let key: string
    let label: string
    if (!due) {
      key = "~none"
      label = "无日期"
    } else if (differenceInCalendarDays(due.date, new Date()) < 0) {
      key = "0-overdue"
      label = "已过期"
    } else {
      key = `1-${format(due.date, "yyyy-MM-dd")}`
      label = dayLabel(due.date)
    }
    const group = groups.get(key) ?? { key, label, tasks: [] }
    group.tasks.push(task)
    groups.set(key, group)
  }
  return [...groups.values()].sort((a, b) => (a.key < b.key ? -1 : 1))
}
