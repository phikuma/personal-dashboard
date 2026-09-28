import type { CSSProperties } from "react"

import { useLists } from "@/features/lists/api"

/** List color as a CSS color; falls back to the theme's primary. */
export function useListColor() {
  const { data: lists = [] } = useLists()
  const colors = new Map(lists.map((l) => [l.id, l.color]))
  return (listId: string) => colors.get(listId) ?? "var(--primary)"
}

export function chipStyle(color: string): CSSProperties {
  return { borderLeftColor: color, backgroundColor: `color-mix(in oklab, ${color} 14%, transparent)` }
}
