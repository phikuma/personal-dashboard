import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import { toDateString } from "@/lib/dates"
import type { ResponseOf, Task, paths } from "@/lib/api/types"

export type CalendarEntry = ResponseOf<paths["/api/v1/calendar"]["get"]>[number]

/** Entries in [start, end) (local dates), including projected occurrences of repeating tasks. */
export function useCalendar(start: Date, end: Date) {
  const s = toDateString(start)
  const e = toDateString(end)
  return useQuery({
    queryKey: ["calendar", s, e],
    queryFn: () => unwrap(api.GET("/api/v1/calendar", { params: { query: { start: s, end: e } } })),
    placeholderData: keepPreviousData,
  })
}

/** Apply a task patch to cached calendar entries right away (projections refresh on refetch). */
export function usePatchCalendar() {
  const qc = useQueryClient()
  return (id: string, patch: Partial<Task>) =>
    qc.setQueriesData<CalendarEntry[]>({ queryKey: ["calendar"] }, (old) =>
      old?.map((e) => (e.task.id === id && !e.projected ? { ...e, task: { ...e.task, ...patch } } : e)),
    )
}
