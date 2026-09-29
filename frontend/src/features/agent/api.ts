import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import type { ResponseOf, paths } from "@/lib/api/types"
import { invalidateTaskData } from "@/features/tasks/api"

export type AgentRun = ResponseOf<paths["/api/v1/agent/runs/{id}"]["get"]>
export type RefineResult = components["schemas"]["RefineResult"]
export type ExecuteResult = components["schemas"]["ExecuteResult"]
export type RunDiff = ResponseOf<paths["/api/v1/agent/runs/{id}/diff"]["get"]>
export type AgentStatus = ResponseOf<paths["/api/v1/agent/status"]["get"]>

export const ACTIVE_RUN_STATES: AgentRun["status"][] = ["queued", "running", "waiting_auth"]
export const isActive = (run?: AgentRun) => !!run && ACTIVE_RUN_STATES.includes(run.status)
export const KIND_LABELS: Record<AgentRun["kind"], string> = {
  refine: "完善",
  triage: "分析",
  execute: "交给 Agent",
  followup: "追问",
  scheduled: "定时执行",
  deliver: "交付",
  knowledge: "更新总览",
  report: "周报",
}

/** execute / followup / scheduled / deliver: runs that may produce files and end in review. */
export const isExecution = (run?: AgentRun) =>
  !!run && (run.kind === "execute" || run.kind === "followup" || run.kind === "scheduled" || run.kind === "deliver")

export const refineResult = (run?: AgentRun) =>
  run?.kind === "refine" && run.result ? (run.result as RefineResult) : null
export const executeResult = (run?: AgentRun) =>
  isExecution(run) && run?.result ? (run.result as ExecuteResult) : null

/** Runs for one task, newest first; polls while one is in flight. */
export function useTaskRuns(taskId: string) {
  return useQuery({
    queryKey: ["agent", "runs", taskId],
    queryFn: () => unwrap(api.GET("/api/v1/agent/runs", { params: { query: { task_id: taskId, limit: 10 } } })),
    refetchInterval: (query) => (isActive(query.state.data?.[0]) ? 3000 : false),
  })
}

/** When the latest run leaves an active state, the runner has changed the task too. */
export function useRefreshTaskOnRunFinish(run?: AgentRun) {
  const qc = useQueryClient()
  const [seenActive, setSeenActive] = useState(false)
  const active = isActive(run)
  useEffect(() => {
    if (active) setSeenActive(true)
    else if (seenActive) {
      setSeenActive(false)
      void invalidateTaskData(qc)
    }
  }, [active, seenActive, qc])
}

function useInvalidateAgent() {
  const qc = useQueryClient()
  return () => Promise.all([qc.invalidateQueries({ queryKey: ["agent"] }), invalidateTaskData(qc)])
}

export function useRefine() {
  const invalidate = useInvalidateAgent()
  return useMutation({
    mutationFn: (taskId: string) =>
      unwrap(api.POST("/api/v1/tasks/{id}/agent/refine", { params: { path: { id: taskId } } })),
    onSettled: invalidate,
  })
}

/** Hand the whole task over: the runner makes its folder a Codex project and starts on it. */
export function useHandOff() {
  const invalidate = useInvalidateAgent()
  return useMutation({
    mutationFn: ({ taskId, message }: { taskId: string; message?: string | null }) =>
      unwrap(
        api.POST("/api/v1/tasks/{id}/agent/execute", {
          params: { path: { id: taskId } },
          body: { message: message?.trim() || null },
        }),
      ),
    onSettled: invalidate,
  })
}

export function useFollowup() {
  const invalidate = useInvalidateAgent()
  return useMutation({
    mutationFn: ({ taskId, message }: { taskId: string; message: string }) =>
      unwrap(
        api.POST("/api/v1/tasks/{id}/agent/followup", { params: { path: { id: taskId } }, body: { message } }),
      ),
    onSettled: invalidate,
  })
}

/** File list and patch between a run's before/after snapshots. */
export function useRunDiff(run: AgentRun | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["agent", "diff", run?.id],
    queryFn: () => unwrap(api.GET("/api/v1/agent/runs/{id}/diff", { params: { path: { id: run!.id } } })),
    enabled: enabled && !!run?.commit_before && !!run?.commit_after,
    staleTime: Infinity,
  })
}

export function useCancelRun() {
  const invalidate = useInvalidateAgent()
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap(api.POST("/api/v1/agent/runs/{id}/cancel", { params: { path: { id: runId } } })),
    onSettled: invalidate,
  })
}

export const loginInFlight = (s?: AgentStatus) => s?.login_state === "requested" || s?.login_state === "waiting_user"

/** Polls every 15 s, and every 2 s while a device-code login is in progress. */
export function useAgentStatus() {
  return useQuery({
    queryKey: ["agent", "status"],
    queryFn: () => unwrap(api.GET("/api/v1/agent/status")),
    refetchInterval: (query) => (loginInFlight(query.state.data) ? 2000 : 15000),
  })
}

export function useAgentLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/agent/login")),
    onSettled: () => qc.invalidateQueries({ queryKey: ["agent", "status"] }),
  })
}

export type RunEvent = { ts: string; method: string; payload: Record<string, unknown> }

/** Live (and replayed) events of one run over SSE. */
export function useRunEvents(runId: string | null) {
  const [events, setEvents] = useState<RunEvent[]>([])
  const [done, setDone] = useState(false)

  useEffect(() => {
    setEvents([])
    setDone(false)
    if (!runId) return
    const source = new EventSource(`/api/v1/agent/runs/${runId}/events`)
    source.onmessage = (e) => {
      try {
        const event = JSON.parse(e.data) as RunEvent
        // Token deltas and usage updates are noise in a log view.
        if (event.method.endsWith("/delta") || event.method === "thread/tokenUsage/updated") return
        setEvents((prev) => [...prev, event])
      } catch {
        // ignore malformed lines
      }
    }
    source.addEventListener("end", () => {
      setDone(true)
      source.close()
    })
    return () => source.close()
  }, [runId])

  return { events, done }
}
