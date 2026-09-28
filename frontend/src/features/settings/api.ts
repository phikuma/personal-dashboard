import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { SettingsUpdate } from "@/lib/api/types"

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
