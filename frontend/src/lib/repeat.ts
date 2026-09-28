/** RRULE bodies (no DTSTART) as stored in `repeat_rule`, and their Chinese descriptions. */

export const WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"] as const
export type Weekday = (typeof WEEKDAYS)[number]
export const WEEKDAY_LABELS: Record<Weekday, string> = {
  MO: "一",
  TU: "二",
  WE: "三",
  TH: "四",
  FR: "五",
  SA: "六",
  SU: "日",
}
const WORKDAYS: Weekday[] = ["MO", "TU", "WE", "TH", "FR"]

export type Freq = "DAILY" | "WEEKLY" | "MONTHLY" | "YEARLY"
export type RepeatSpec = { freq: Freq; interval: number; byday: Weekday[]; bymonthday: number | null }

/** date-fns getDay() (0 = Sunday) to an RRULE weekday. */
export const weekdayOf = (date: Date): Weekday => WEEKDAYS[(date.getDay() + 6) % 7]

export function parseRule(rule: string | null | undefined): RepeatSpec | null {
  if (!rule) return null
  const parts = Object.fromEntries(
    rule
      .replace(/^RRULE:/i, "")
      .split(";")
      .map((p) => p.split("=") as [string, string]),
  )
  const freq = parts.FREQ as Freq | undefined
  if (!freq || !["DAILY", "WEEKLY", "MONTHLY", "YEARLY"].includes(freq)) return null
  return {
    freq,
    interval: Number(parts.INTERVAL ?? 1) || 1,
    byday: parts.BYDAY ? (parts.BYDAY.split(",") as Weekday[]).filter((d) => WEEKDAYS.includes(d)) : [],
    bymonthday: parts.BYMONTHDAY ? Number(parts.BYMONTHDAY) : null,
  }
}

export function buildRule(spec: RepeatSpec): string {
  const parts = [`FREQ=${spec.freq}`]
  if (spec.interval > 1) parts.push(`INTERVAL=${spec.interval}`)
  if (spec.freq === "WEEKLY" && spec.byday.length) {
    parts.push(`BYDAY=${WEEKDAYS.filter((d) => spec.byday.includes(d)).join(",")}`)
  }
  if (spec.freq === "MONTHLY" && spec.bymonthday) parts.push(`BYMONTHDAY=${spec.bymonthday}`)
  return parts.join(";")
}

const UNIT: Record<Freq, string> = { DAILY: "天", WEEKLY: "周", MONTHLY: "月", YEARLY: "年" }

/** "每天", "每个工作日", "每周一、三", "每 2 周", "每月 15 日", "每年"… Falls back to the raw rule. */
export function describeRule(rule: string | null | undefined): string | null {
  const spec = parseRule(rule)
  if (!spec) return rule ?? null
  const every = spec.interval > 1 ? `每 ${spec.interval} ${spec.freq === "MONTHLY" ? "个月" : UNIT[spec.freq]}` : null
  switch (spec.freq) {
    case "DAILY":
      return every ?? "每天"
    case "WEEKLY": {
      const days = WEEKDAYS.filter((d) => spec.byday.includes(d))
      if (spec.interval === 1 && days.length === 5 && WORKDAYS.every((d) => days.includes(d))) return "每个工作日"
      if (spec.interval === 1 && days.length === 2 && days.includes("SA") && days.includes("SU")) return "每个周末"
      const list = days.map((d) => WEEKDAY_LABELS[d]).join("、")
      if (every) return list ? `${every}（周${list}）` : every
      return `每周${list}`
    }
    case "MONTHLY":
      return `${every ?? "每月"}${spec.bymonthday ? ` ${spec.bymonthday} 日` : ""}`
    case "YEARLY":
      return every ?? "每年"
  }
}

/** Common presets for a task anchored on `date`. */
export function repeatPresets(date: Date): { label: string; rule: string }[] {
  const day = weekdayOf(date)
  return [
    { label: "每天", rule: "FREQ=DAILY" },
    { label: "每个工作日", rule: `FREQ=WEEKLY;BYDAY=${WORKDAYS.join(",")}` },
    { label: `每周${WEEKDAY_LABELS[day]}`, rule: `FREQ=WEEKLY;BYDAY=${day}` },
    { label: `每月 ${date.getDate()} 日`, rule: `FREQ=MONTHLY;BYMONTHDAY=${date.getDate()}` },
    { label: `每年 ${date.getMonth() + 1} 月 ${date.getDate()} 日`, rule: "FREQ=YEARLY" },
  ]
}
