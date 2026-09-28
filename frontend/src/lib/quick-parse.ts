import {
  addDays,
  addMonths,
  addWeeks,
  addYears,
  endOfMonth,
  isBefore,
  setDate,
  startOfDay,
  startOfWeek,
} from "date-fns"

import { WEEKDAYS, buildRule, weekdayOf, type Freq, type Weekday } from "@/lib/repeat"

/** Quick-add smart recognition (ARCHITECTURE §8.1): dates, times, repeats, #tag, !priority, ^list, @agent. */

export type TokenKind = "repeat" | "date" | "time" | "tag" | "priority" | "list" | "agent"
export type Token = { kind: TokenKind; text: string; start: number; end: number }

export type QuickParse = {
  title: string
  tokens: Token[]
  date: Date | null
  time: { h: number; m: number } | null
  repeat: string | null
  tags: string[]
  priority: 0 | 1 | 3 | 5 | null
  listId: string | null
  agent: boolean
}

export const tokenKey = (t: Pick<Token, "kind" | "text">) => `${t.kind}:${t.text}`

const CN_DIGITS: Record<string, number> = { 零: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 }
const NUM = "(?:\\d{1,2}|[一二两三四五六七八九十]{1,3})"

/** "12", "十二", "二十", "三十一" → number. */
function num(text: string): number {
  if (/^\d+$/.test(text)) return Number(text)
  if (text === "十") return 10
  const [tens, ones] = text.includes("十") ? text.split("十") : ["", text]
  return (text.includes("十") ? (tens ? CN_DIGITS[tens] : 1) * 10 : 0) + (ones ? CN_DIGITS[ones] : 0)
}

const WEEKDAY_CHARS: Record<string, Weekday> = {
  一: "MO",
  二: "TU",
  三: "WE",
  四: "TH",
  五: "FR",
  六: "SA",
  日: "SU",
  天: "SU",
  "1": "MO",
  "2": "TU",
  "3": "WE",
  "4": "TH",
  "5": "FR",
  "6": "SA",
  "7": "SU",
}
const WEEKDAY_CLASS = "[一二三四五六日天1-7]"
const WEEK = "(?:周|星期|礼拜)"

/** The date of `day` in the Monday-based week that starts `weeks` after the current one. */
function weekday(now: Date, day: Weekday, weeks: number): Date {
  return addDays(addWeeks(startOfWeek(now, { weekStartsOn: 1 }), weeks), WEEKDAYS.indexOf(day))
}

/** Next date (today included) that falls on one of `days`. */
function nextWeekday(now: Date, days: Weekday[]): Date {
  for (let i = 0; i < 7; i++) {
    const d = addDays(now, i)
    if (days.includes(weekdayOf(d))) return d
  }
  return now
}

/** month/day in the current year, or next year if that's already past. */
function monthDay(today: Date, month: number, day: number, year?: number): Date | null {
  if (month < 1 || month > 12 || day < 1 || day > 31) return null
  let d = new Date(year ?? today.getFullYear(), month - 1, day)
  if (d.getMonth() !== month - 1) return null
  if (year === undefined && isBefore(d, today)) d = addYears(d, 1)
  return d
}

type Rule<T> = { re: RegExp; parse: (m: RegExpExecArray, today: Date) => T | null }

const REPEAT_RULES: Rule<{ freq: Freq; interval?: number; byday?: Weekday[]; bymonthday?: number }>[] = [
  { re: /每(?:个)?工作日/, parse: () => ({ freq: "WEEKLY", byday: ["MO", "TU", "WE", "TH", "FR"] }) },
  { re: /每(?:个)?周末/, parse: () => ({ freq: "WEEKLY", byday: ["SA", "SU"] }) },
  {
    re: new RegExp(`每(?:个)?${WEEK}((?:${WEEKDAY_CLASS}[、,，和]?)+)`),
    parse: (m) => ({
      freq: "WEEKLY",
      byday: [...new Set([...m[1]].flatMap((c) => (WEEKDAY_CHARS[c] ? [WEEKDAY_CHARS[c]] : [])))],
    }),
  },
  {
    re: new RegExp(`每(?:个)?月(${NUM})[日号]`),
    parse: (m) => {
      const day = num(m[1])
      return day >= 1 && day <= 31 ? { freq: "MONTHLY", bymonthday: day } : null
    },
  },
  {
    re: new RegExp(`每(${NUM})(?:个)?(天|日|周|星期|个?月|年)`),
    parse: (m) => {
      const interval = num(m[1])
      const unit = m[2].replace("个", "")
      const freq: Freq =
        unit === "天" || unit === "日" ? "DAILY" : unit === "月" ? "MONTHLY" : unit === "年" ? "YEARLY" : "WEEKLY"
      return interval >= 1 ? { freq, interval } : null
    },
  },
  { re: /每天|每日/, parse: () => ({ freq: "DAILY" }) },
  { re: new RegExp(`每(?:个)?${WEEK}`), parse: () => ({ freq: "WEEKLY" }) },
  { re: /每(?:个)?月/, parse: () => ({ freq: "MONTHLY" }) },
  { re: /每年/, parse: () => ({ freq: "YEARLY" }) },
]

const DATE_RULES: Rule<Date>[] = [
  {
    re: /(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})[日号]?/,
    parse: (m, t) => monthDay(t, Number(m[2]), Number(m[3]), Number(m[1])),
  },
  { re: new RegExp(`(${NUM})月(${NUM})[日号]`), parse: (m, t) => monthDay(t, num(m[1]), num(m[2])) },
  { re: /(?<![\d/])(1[0-2]|0?[1-9])\/(3[01]|[12]\d|0?[1-9])(?![\d/])/, parse: (m, t) => monthDay(t, Number(m[1]), Number(m[2])) },
  { re: /大后天/, parse: (_, t) => addDays(t, 3) },
  { re: /后天/, parse: (_, t) => addDays(t, 2) },
  { re: /明天|明日|明早|明晚/, parse: (_, t) => addDays(t, 1) },
  { re: /今天|今日|今晚|今早/, parse: (_, t) => t },
  {
    re: new RegExp(`(下下|下|这|本)?(?:个)?${WEEK}(${WEEKDAY_CLASS})`),
    parse: (m, t) => {
      const day = WEEKDAY_CHARS[m[2]]
      if (m[1] === "下下") return weekday(t, day, 2)
      if (m[1] === "下") return weekday(t, day, 1)
      if (m[1]) return weekday(t, day, 0)
      return nextWeekday(t, [day])
    },
  },
  { re: new RegExp(`下(?:个)?${WEEK}`), parse: (_, t) => weekday(t, "MO", 1) },
  { re: /下(?:个)?月/, parse: (_, t) => addMonths(t, 1) },
  { re: /月底/, parse: (_, t) => endOfMonth(t) },
  {
    re: new RegExp(`(${NUM})(天|周|个?星期|个?礼拜|个月)(?:以)?后`),
    parse: (m, t) => {
      const n = num(m[1])
      if (m[2] === "天") return addDays(t, n)
      if (m[2] === "个月") return addMonths(t, n)
      return addWeeks(t, n)
    },
  },
  {
    re: new RegExp(`(?<![月\\d])(${NUM})[号]`),
    parse: (m, t) => {
      const day = num(m[1])
      if (day < 1 || day > 31) return null
      const d = setDate(t, day)
      return isBefore(d, t) ? setDate(addMonths(t, 1), day) : d
    },
  },
]

const PERIOD = "(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|明晚|明早|今早)?"
type Time = { h: number; m: number; day?: number }
const TIME_RULES: Rule<Time>[] = [
  {
    re: new RegExp(`${PERIOD}\\s?([01]?\\d|2[0-3])[:：]([0-5]\\d)(?!\\d)`),
    parse: (m) => withPeriod(m[1], Number(m[2]), Number(m[3]), true),
  },
  {
    re: new RegExp(`${PERIOD}(${NUM})[点時时](?:(半)|(一刻)|(三刻)|(${NUM})分?)?`),
    parse: (m) => {
      const minute = m[3] ? 30 : m[4] ? 15 : m[5] ? 45 : m[6] ? num(m[6]) : 0
      return withPeriod(m[1], num(m[2]), minute, false)
    },
  },
  {
    re: /(?<![\d:])(\d{1,2})(?::([0-5]\d))?\s?(am|pm)\b/i,
    parse: (m) => {
      const h = Number(m[1]) % 12
      return h <= 11 ? { h: m[3].toLowerCase() === "pm" ? h + 12 : h, m: Number(m[2] ?? 0) } : null
    },
  },
]

/** Periods that also name the day. */
const PERIOD_DAY: Record<string, number> = { 今晚: 0, 今早: 0, 明晚: 1, 明早: 1 }

function withPeriod(period: string | undefined, h: number, m: number, clock: boolean): Time | null {
  if (h > 24 || m > 59) return null
  if (h === 24) h = 0
  const pm = ["下午", "傍晚", "晚上", "今晚", "明晚"].includes(period ?? "")
  if (pm && h < 12) h += 12
  else if (period === "中午" && h < 3) h += 12
  // "3点开会" almost never means 3 a.m.; 24-hour "3:00" is taken literally.
  else if (!period && !clock && h >= 1 && h <= 6) h += 12
  return { h, m, day: period ? PERIOD_DAY[period] : undefined }
}

const PRIORITY: Record<string, 0 | 1 | 3 | 5> = { 高: 5, 中: 3, 低: 1, 无: 0, "5": 5, "3": 3, "1": 1, "0": 0 }

type ListLike = { id: string; name: string }

export function parseQuickAdd(
  input: string,
  { now = new Date(), lists = [], ignored = new Set<string>() }: { now?: Date; lists?: ListLike[]; ignored?: Set<string> } = {},
): QuickParse {
  const today = startOfDay(now)
  const tokens: Token[] = []
  const free = (start: number, end: number) => tokens.every((t) => end <= t.start || start >= t.end)

  /** First match of `re` that doesn't overlap an earlier token and isn't ignored. */
  function claim<T>(kind: TokenKind, rules: Rule<T>[]): T | null {
    for (const rule of rules) {
      const re = new RegExp(rule.re.source, rule.re.flags.includes("g") ? rule.re.flags : rule.re.flags + "g")
      for (let m = re.exec(input); m; m = re.exec(input)) {
        const token = { kind, text: m[0].trim(), start: m.index, end: m.index + m[0].length }
        // On a miss, retry from the next character: a shorter match may start inside this one.
        re.lastIndex = m.index + 1
        if (!token.text || !free(token.start, token.end) || ignored.has(tokenKey(token))) continue
        const value = rule.parse(m, today)
        if (value === null) continue
        tokens.push(token)
        return value
      }
    }
    return null
  }

  const tags: string[] = []
  for (const m of input.matchAll(/[#＃]([^\s#＃!！^@]+)/g)) {
    const token = { kind: "tag" as const, text: m[0], start: m.index, end: m.index + m[0].length }
    if (ignored.has(tokenKey(token))) continue
    tokens.push(token)
    tags.push(m[1])
  }
  const priority = claim("priority", [
    { re: /[!！](高|中|低|无|[0135])(?=\s|$)/, parse: (m) => PRIORITY[m[1]] },
  ])
  const listId = claim("list", [
    {
      re: /\^(\S+)/,
      parse: (m) => {
        const q = m[1].toLowerCase()
        return lists.find((l) => l.name.toLowerCase() === q)?.id ?? lists.find((l) => l.name.toLowerCase().startsWith(q))?.id ?? null
      },
    },
  ])
  const agent = claim("agent", [{ re: /@(?:agent|ai)\b/i, parse: () => true }]) ?? false

  // Order matters: "每周一" is a repeat, not a date; "今晚8点" is one time token, not 今晚 + 8点.
  const repeatSpec = claim("repeat", REPEAT_RULES)
  const time = claim("time", TIME_RULES)
  let date = claim("date", DATE_RULES)
  if (!date && time?.day !== undefined) date = addDays(today, time.day)

  let repeat: string | null = null
  if (repeatSpec) {
    repeat = buildRule({ interval: 1, byday: [], bymonthday: null, ...repeatSpec })
    if (!date) {
      if (repeatSpec.byday?.length) date = nextWeekday(today, repeatSpec.byday)
      else if (repeatSpec.bymonthday) {
        const d = setDate(today, repeatSpec.bymonthday)
        date = isBefore(d, today) ? setDate(addMonths(today, 1), repeatSpec.bymonthday) : d
      } else date = today
    }
  }
  if (time && !date) {
    // A bare time that has already passed today most likely means tomorrow.
    const at = new Date(today)
    at.setHours(time.h, time.m)
    date = at.getTime() <= now.getTime() ? addDays(today, 1) : today
  }

  const cut = [...tokens].sort((a, b) => b.start - a.start)
  let title = input
  for (const t of cut) title = title.slice(0, t.start) + " " + title.slice(t.end)
  title = title.replace(/\s+/g, " ").trim()

  tokens.sort((a, b) => a.start - b.start)
  return { title, tokens, date, time: time && { h: time.h, m: time.m }, repeat, tags, priority, listId, agent }
}
