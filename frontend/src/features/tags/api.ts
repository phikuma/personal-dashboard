import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { TagCreate, TagUpdate } from "@/lib/api/types"
import { invalidateTaskData } from "@/features/tasks/api"

export function useTags() {
  return useQuery({
    queryKey: ["tags"],
    queryFn: () => unwrap(api.GET("/api/v1/tags")),
  })
}

export function useCreateTag() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TagCreate) => unwrap(api.POST("/api/v1/tags", { body })),
    onSettled: () => qc.invalidateQueries({ queryKey: ["tags"] }),
  })
}

export function useUpdateTag() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TagUpdate }) =>
      unwrap(api.PATCH("/api/v1/tags/{id}", { params: { path: { id } }, body })),
    onSettled: () => qc.invalidateQueries({ queryKey: ["tags"] }),
  })
}

export function useDeleteTag() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/tags/{id}", { params: { path: { id } } })),
    onSettled: () =>
      Promise.all([qc.invalidateQueries({ queryKey: ["tags"] }), invalidateTaskData(qc)]),
  })
}
