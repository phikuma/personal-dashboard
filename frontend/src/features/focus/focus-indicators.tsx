import { useEffect } from "react"

import { SidebarMenuBadge } from "@/components/ui/sidebar"
import { PHASE_LABELS, formatClock, useFocusClock } from "@/features/focus/use-focus-clock"

/** Sidebar badge with the live countdown; isolated so only it re-renders every second. */
export function FocusNavBadge() {
  const { active, paused, display } = useFocusClock()
  if (!active) return null
  return (
    <SidebarMenuBadge className={paused ? "text-muted-foreground" : "text-primary"}>
      {formatClock(display)}
    </SidebarMenuBadge>
  )
}

/** Shows the countdown in the browser tab while a timer runs. */
export function FocusDocumentTitle() {
  const { timer, active, paused, display } = useFocusClock()
  useEffect(() => {
    const base = "Dashboard"
    if (!active || !timer) {
      document.title = base
      return
    }
    document.title = `${formatClock(display)} ${paused ? "已暂停" : PHASE_LABELS[timer.phase]} · ${base}`
  }, [timer, active, paused, display])
  return null
}
