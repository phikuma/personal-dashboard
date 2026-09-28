import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { paths } from "@/lib/api/schema"

type Json<T> = T extends { responses: { 200: { content: { "application/json": infer R } } } } ? R : never

export type FocusTimer = Json<paths["/api/v1/focus/timer"]["get"]>
export type FocusSession = Json<paths["/api/v1/focus/sessions"]["get"]>[number]
export type FocusStats = Json<paths["/api/v1/focus/stats"]["get"]>
export type FocusMode = FocusTimer["mode"]

const timerKey = ["focus", "timer"] as const

export function useFocusTimer() {
  return useQuery({
    queryKey: timerKey,
    queryFn: () => unwrap(api.GET("/api/v1/focus/timer")),
    // Other devices can change the timer; poll slowly while it runs.
    refetchInterval: (query) => (query.state.data && query.state.data.phase !== "idle" ? 60_000 : false),
  })
}

export function useFocusStats(taskId?: string) {
  return useQuery({
    queryKey: ["focus", "stats", taskId ?? null],
    queryFn: () => unwrap(api.GET("/api/v1/focus/stats", { params: { query: { task_id: taskId } } })),
  })
}

export function useFocusSessions(limit = 20) {
  return useQuery({
    queryKey: ["focus", "sessions", limit],
    queryFn: () => unwrap(api.GET("/api/v1/focus/sessions", { params: { query: { limit } } })),
  })
}

type Action = "pause" | "resume" | "stop" | "skip"

const actionCall = {
  pause: () => api.POST("/api/v1/focus/pause"),
  resume: () => api.POST("/api/v1/focus/resume"),
  stop: () => api.POST("/api/v1/focus/stop"),
  skip: () => api.POST("/api/v1/focus/skip"),
} satisfies Record<Action, () => unknown>

/** Every action returns the new timer; stats and sessions may have changed too. */
export function useFocusActions() {
  const qc = useQueryClient()
  const onSuccess = (timer: FocusTimer) => {
    qc.setQueryData(timerKey, timer)
    return qc.invalidateQueries({ queryKey: ["focus"], predicate: (q) => q.queryKey[1] !== "timer" })
  }
  const start = useMutation({
    mutationFn: (body: { mode: FocusMode; task_id?: string | null }) =>
      unwrap(api.POST("/api/v1/focus/start", { body })),
    onSuccess,
  })
  const act = useMutation({
    mutationFn: (action: Action) => unwrap(actionCall[action]()),
    onSuccess,
  })
  return { start, act }
}
