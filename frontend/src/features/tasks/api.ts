import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, unwrap } from "@/lib/api/client"
import { formatDue, taskDue } from "@/lib/dates"
import type { Task, TaskCreate, TaskMove, TaskUpdate } from "@/lib/api/types"

export type SmartView = "inbox" | "today" | "tomorrow" | "next7" | "completed" | "trash" | "agent"
export type TaskStatusFilter = "open" | "done" | "all"

export type TaskScope =
  | { kind: "view"; view: SmartView }
  | { kind: "list"; listId: string }
  | { kind: "tag"; tagId: string }

function scopeQuery(scope: TaskScope, status: TaskStatusFilter) {
  switch (scope.kind) {
    case "view":
      return { view: scope.view, status }
    case "list":
      return { list_id: scope.listId, status }
    case "tag":
      return { tag_id: scope.tagId, status }
  }
}

export const taskKeys = {
  all: ["tasks"] as const,
  scope: (scope: TaskScope, status: TaskStatusFilter) => ["tasks", scope, status] as const,
  detail: (id: string) => ["task", id] as const,
}

export function useTasks(scope: TaskScope, status: TaskStatusFilter = "open", enabled = true) {
  return useQuery({
    queryKey: taskKeys.scope(scope, status),
    queryFn: () =>
      unwrap(api.GET("/api/v1/tasks", { params: { query: scopeQuery(scope, status) } })),
    enabled,
  })
}

export function useTask(id: string | null) {
  return useQuery({
    queryKey: taskKeys.detail(id ?? ""),
    queryFn: () => unwrap(api.GET("/api/v1/tasks/{id}", { params: { path: { id: id! } } })),
    enabled: !!id,
  })
}

/** Past occurrences of a repeating task, newest first. */
export function useCompletions(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["task", id, "completions"],
    queryFn: () => unwrap(api.GET("/api/v1/tasks/{id}/completions", { params: { path: { id } } })),
    enabled,
  })
}

/** Everything a task mutation can affect: task lists, details, sidebar counts. */
export function invalidateTaskData(qc: QueryClient) {
  return Promise.all([
    qc.invalidateQueries({ queryKey: taskKeys.all }),
    qc.invalidateQueries({ queryKey: ["task"] }),
    qc.invalidateQueries({ queryKey: ["views", "counts"] }),
    qc.invalidateQueries({ queryKey: ["lists"] }),
    qc.invalidateQueries({ queryKey: ["calendar"] }),
    qc.invalidateQueries({ queryKey: ["review"] }),
  ])
}

/** Apply a local patch to every cached copy of a task. Returns a rollback function. */
function patchCachedTask(qc: QueryClient, id: string, patch: (t: Task) => Task) {
  const lists = qc.getQueriesData<Task[]>({ queryKey: taskKeys.all })
  const detail = qc.getQueryData<Task>(taskKeys.detail(id))
  qc.setQueriesData<Task[]>({ queryKey: taskKeys.all }, (old) =>
    old?.map((t) => (t.id === id ? patch(t) : t)),
  )
  if (detail) qc.setQueryData<Task>(taskKeys.detail(id), patch(detail))
  return () => {
    for (const [key, data] of lists) qc.setQueryData(key, data)
    if (detail) qc.setQueryData(taskKeys.detail(id), detail)
  }
}

export function useCreateTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskCreate) => unwrap(api.POST("/api/v1/tasks", { body })),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useUpdateTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TaskUpdate }) =>
      unwrap(api.PATCH("/api/v1/tasks/{id}", { params: { path: { id } }, body })),
    onMutate: async ({ id, body }) => {
      await qc.cancelQueries({ queryKey: taskKeys.all })
      // Completing a repeating task moves it to the next occurrence server-side; don't flash it done.
      const rollback = patchCachedTask(qc, id, (t) =>
        body.status === "done" && t.repeat_rule ? t : { ...t, ...(body as Partial<Task>) },
      )
      return { rollback }
    },
    onSuccess: (task, { body }) => {
      const due = taskDue(task)
      if (body.status === "done" && task.status === "open" && due) toast.success(`已完成本次，下次：${formatDue(due)}`)
    },
    onError: (_err, _vars, ctx) => ctx?.rollback(),
    onSettled: () => invalidateTaskData(qc),
  })
}

/** `optimistic` is applied to cached copies right away (e.g. a locally computed sort_key). */
export function useMoveTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TaskMove; optimistic?: Partial<Task> }) =>
      unwrap(api.POST("/api/v1/tasks/{id}/move", { params: { path: { id } }, body })),
    onMutate: async ({ id, optimistic }) => {
      if (!optimistic) return
      await qc.cancelQueries({ queryKey: taskKeys.all })
      return { rollback: patchCachedTask(qc, id, (t) => ({ ...t, ...optimistic })) }
    },
    onError: (_err, _vars, ctx) => ctx?.rollback(),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useDeleteTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/tasks/{id}", { params: { path: { id } } })),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useRestoreTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST("/api/v1/tasks/{id}/restore", { params: { path: { id } } })),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useEmptyTrash() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/trash")),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useViewCounts() {
  return useQuery({
    queryKey: ["views", "counts"],
    queryFn: () => unwrap(api.GET("/api/v1/views/counts")),
  })
}
