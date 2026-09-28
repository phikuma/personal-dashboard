import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import { toDateString } from "@/lib/dates"
import type { components } from "@/lib/api/schema"

export type Review = components["schemas"]["Review"]
export type ReviewDay = components["schemas"]["ReviewDay"]
export type ReviewItem = components["schemas"]["ReviewItem"]

/** Everything closed, focused on and run in [start, end), by local day. */
export function useReview(start: Date, end: Date) {
  const s = toDateString(start)
  const e = toDateString(end)
  return useQuery({
    queryKey: ["review", s, e],
    queryFn: () => unwrap(api.GET("/api/v1/review", { params: { query: { start: s, end: e } } })),
    placeholderData: keepPreviousData,
  })
}
