import { useEffect, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { useFocusTimer, type FocusTimer } from "@/features/focus/api"

export const PHASE_LABELS: Record<FocusTimer["phase"], string> = {
  idle: "未开始",
  focus: "专注中",
  short_break: "短休息",
  long_break: "长休息",
}

export type FocusClock = {
  timer: FocusTimer | undefined
  active: boolean
  paused: boolean
  /** Seconds shown on the clock: remaining for countdowns, elapsed for the stopwatch. */
  display: number
  /** 0–1 progress of the current countdown (0 for the stopwatch / idle). */
  progress: number
}

const ms = (iso: string | null | undefined) => (iso ? Date.parse(iso) : 0)

/**
 * Ticking view of the server-side timer. The server owns the state; the client only
 * interpolates between fetches, correcting for clock skew using the server's `now`.
 */
export function useFocusClock(): FocusClock {
  const qc = useQueryClient()
  const { data: timer, dataUpdatedAt } = useFocusTimer()
  const [clientNow, setClientNow] = useState(() => Date.now())

  const active = !!timer && timer.phase !== "idle"
  const paused = !!timer?.paused_at
  useEffect(() => {
    setClientNow(Date.now())
    if (!active || paused) return
    const id = setInterval(() => setClientNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [active, paused, dataUpdatedAt])

  const skew = timer ? ms(timer.now) - dataUpdatedAt : 0
  const now = timer?.paused_at ? ms(timer.paused_at) : clientNow + skew

  let display = 0
  let progress = 0
  if (timer && active) {
    if (timer.ends_at) {
      const total = (ms(timer.ends_at) - ms(timer.started_at)) / 1000 - timer.paused_seconds
      display = Math.min(Math.max(0, Math.ceil((ms(timer.ends_at) - now) / 1000)), Math.round(total))
      progress = total > 0 ? Math.min(1, Math.max(0, 1 - display / total)) : 0
    } else {
      display = Math.max(0, Math.floor((now - ms(timer.started_at)) / 1000) - timer.paused_seconds)
    }
  }

  // A countdown reached zero: let the server advance the phase, then refetch.
  const expired = active && !paused && !!timer?.ends_at && display === 0
  useEffect(() => {
    if (!expired) return
    const id = setTimeout(() => qc.invalidateQueries({ queryKey: ["focus"] }), 800)
    return () => clearTimeout(id)
  }, [expired, qc])

  return { timer, active, paused, display, progress }
}

export function formatClock(seconds: number) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const mm = String(m).padStart(2, "0")
  const ss = String(s).padStart(2, "0")
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

export function formatDuration(seconds: number) {
  const h = Math.floor(seconds / 3600)
  const m = Math.round((seconds % 3600) / 60)
  if (h && m) return `${h} 小时 ${m} 分钟`
  if (h) return `${h} 小时`
  return `${m} 分钟`
}
