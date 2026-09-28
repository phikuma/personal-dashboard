import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import type { ResponseOf, SettingsUpdate, paths } from "@/lib/api/types"

export function useSettings() {
  return useQuery({
    queryKey: ["settings"],
    queryFn: () => unwrap(api.GET("/api/v1/settings")),
  })
}

export function useUpdateSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SettingsUpdate) => unwrap(api.PATCH("/api/v1/settings", { body })),
    onSettled: () => qc.invalidateQueries({ queryKey: ["settings"] }),
  })
}

export function useTestBark() {
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/settings/bark/test")),
  })
}

export type IcsFeed = ResponseOf<paths["/api/v1/ics-feeds"]["get"]>[number]
export type IcsFilters = components["schemas"]["IcsFilters"]
const icsKey = ["ics-feeds"] as const

export function useIcsFeeds() {
  return useQuery({ queryKey: icsKey, queryFn: () => unwrap(api.GET("/api/v1/ics-feeds")) })
}

export function useSaveIcsFeed() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, name, filters }: { id?: string; name: string; filters: IcsFilters }) =>
      id
        ? unwrap(api.PATCH("/api/v1/ics-feeds/{id}", { params: { path: { id } }, body: { name, filters } }))
        : unwrap(api.POST("/api/v1/ics-feeds", { body: { name, filters } })),
    onSettled: () => qc.invalidateQueries({ queryKey: icsKey }),
  })
}

export function useRotateIcsFeed() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/v1/ics-feeds/{id}/rotate", { params: { path: { id } } })),
    onSettled: () => qc.invalidateQueries({ queryKey: icsKey }),
  })
}

export function useDeleteIcsFeed() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/ics-feeds/{id}", { params: { path: { id } } })),
    onSettled: () => qc.invalidateQueries({ queryKey: icsKey }),
  })
}
