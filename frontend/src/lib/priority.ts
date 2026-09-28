export type Priority = 0 | 1 | 3 | 5

export const PRIORITIES: { value: Priority; label: string; className: string }[] = [
  { value: 5, label: "高优先级", className: "text-red-500 border-red-500" },
  { value: 3, label: "中优先级", className: "text-amber-500 border-amber-500" },
  { value: 1, label: "低优先级", className: "text-blue-500 border-blue-500" },
  { value: 0, label: "无优先级", className: "text-muted-foreground border-muted-foreground/60" },
]

export function priorityMeta(value: number) {
  return PRIORITIES.find((p) => p.value === value) ?? PRIORITIES[3]
}
