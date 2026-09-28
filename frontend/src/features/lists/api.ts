import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type {
  FolderCreate,
  FolderUpdate,
  ListCreate,
  ListMove,
  ListUpdate,
  MoveBody,
  Section,
  SectionCreate,
  SectionUpdate,
  TaskList,
} from "@/lib/api/types"
import { invalidateTaskData } from "@/features/tasks/api"

export function useLists() {
  return useQuery({
    queryKey: ["lists"],
    queryFn: () => unwrap(api.GET("/api/v1/lists")),
  })
}

export function useFolders() {
  return useQuery({
    queryKey: ["folders"],
    queryFn: () => unwrap(api.GET("/api/v1/folders")),
  })
}

export function useSections(listId: string | null) {
  return useQuery({
    queryKey: ["sections", listId],
    queryFn: () =>
      unwrap(api.GET("/api/v1/lists/{list_id}/sections", { params: { path: { list_id: listId! } } })),
    enabled: !!listId,
  })
}

function useInvalidate(...keys: string[]) {
  const qc = useQueryClient()
  return () => Promise.all(keys.map((k) => qc.invalidateQueries({ queryKey: [k] })))
}

export function useCreateList() {
  const invalidate = useInvalidate("lists")
  return useMutation({
    mutationFn: (body: ListCreate) => unwrap(api.POST("/api/v1/lists", { body })),
    onSettled: invalidate,
  })
}

export function useUpdateList() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ListUpdate }) =>
      unwrap(api.PATCH("/api/v1/lists/{id}", { params: { path: { id } }, body })),
    onMutate: async ({ id, body }) => {
      await qc.cancelQueries({ queryKey: ["lists"] })
      const previous = qc.getQueryData<TaskList[]>(["lists"])
      const { archived: _archived, ...fields } = body
      qc.setQueryData<TaskList[]>(["lists"], (old) =>
        old?.map((l) => (l.id === id ? ({ ...l, ...fields } as TaskList) : l)),
      )
      return { previous }
    },
    onError: (_err, _vars, ctx) => ctx?.previous && qc.setQueryData(["lists"], ctx.previous),
    onSettled: () => qc.invalidateQueries({ queryKey: ["lists"] }),
  })
}

export function useDeleteList() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/lists/{id}", { params: { path: { id } } })),
    onSettled: () => invalidateTaskData(qc),
  })
}

export function useMoveList() {
  const invalidate = useInvalidate("lists")
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ListMove }) =>
      unwrap(api.POST("/api/v1/lists/{id}/move", { params: { path: { id } }, body })),
    onSettled: invalidate,
  })
}

export function useCreateFolder() {
  const invalidate = useInvalidate("folders")
  return useMutation({
    mutationFn: (body: FolderCreate) => unwrap(api.POST("/api/v1/folders", { body })),
    onSettled: invalidate,
  })
}

export function useUpdateFolder() {
  const invalidate = useInvalidate("folders")
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: FolderUpdate }) =>
      unwrap(api.PATCH("/api/v1/folders/{id}", { params: { path: { id } }, body })),
    onSettled: invalidate,
  })
}

export function useDeleteFolder() {
  const invalidate = useInvalidate("folders", "lists")
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/folders/{id}", { params: { path: { id } } })),
    onSettled: invalidate,
  })
}

export function useCreateSection(listId: string) {
  const invalidate = useInvalidate("sections")
  return useMutation({
    mutationFn: (body: SectionCreate) =>
      unwrap(api.POST("/api/v1/lists/{list_id}/sections", { params: { path: { list_id: listId } }, body })),
    onSettled: invalidate,
  })
}

export function useUpdateSection() {
  const invalidate = useInvalidate("sections")
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: SectionUpdate }) =>
      unwrap(api.PATCH("/api/v1/sections/{id}", { params: { path: { id } }, body })),
    onSettled: invalidate,
  })
}

export function useDeleteSection() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/sections/{id}", { params: { path: { id } } })),
    onSettled: () =>
      Promise.all([qc.invalidateQueries({ queryKey: ["sections"] }), invalidateTaskData(qc)]),
  })
}

/** `reordered` is the list's full section array in its new order, shown until the server confirms. */
export function useMoveSection() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MoveBody; listId: string; reordered: Section[] }) =>
      unwrap(api.POST("/api/v1/sections/{id}/move", { params: { path: { id } }, body })),
    onMutate: async ({ listId, reordered }) => {
      await qc.cancelQueries({ queryKey: ["sections", listId] })
      const previous = qc.getQueryData<Section[]>(["sections", listId])
      qc.setQueryData(["sections", listId], reordered)
      return { previous, listId }
    },
    onError: (_err, _vars, ctx) => ctx?.previous && qc.setQueryData(["sections", ctx.listId], ctx.previous),
    onSettled: () => qc.invalidateQueries({ queryKey: ["sections"] }),
  })
}
