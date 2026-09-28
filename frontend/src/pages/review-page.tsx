import { useSearchParams } from "react-router"
import { addDays, addWeeks, format, isAfter, isSameDay, isSameMonth, isToday, parseISO, startOfDay, startOfWeek } from "date-fns"
import { zhCN } from "date-fns/locale"
import {
  BotIcon,
  CheckCircle2Icon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CircleSlashIcon,
  RepeatIcon,
  TimerIcon,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { toDateString } from "@/lib/dates"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { formatDuration } from "@/features/focus/use-focus-clock"
import { useReview, type Review, type ReviewDay, type ReviewItem } from "@/features/review/api"
import { WeekReports } from "@/features/review/reports"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import { PageFrame } from "@/pages/task-page"

const monday = (date: Date) => startOfWeek(date, { weekStartsOn: 1 })

const ITEM_ICON = {
  done: CheckCircle2Icon,
  repeat: RepeatIcon,
  wont_do: CircleSlashIcon,
} as const

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg border px-3 py-2.5">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="pt-0.5 text-xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="truncate text-xs text-muted-foreground">{hint}</div>}
    </div>
  )
}

function Summary({ review }: { review: Review }) {
  const t = review.totals
  const closed = t.done + t.repeat
  const top = review.lists[0]?.count ?? 0
  return (
    <div className="grid grid-cols-1 gap-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat
          label="完成"
          value={closed}
          hint={[t.repeat && `重复 ${t.repeat} 次`, t.wont_do && `放弃 ${t.wont_do}`].filter(Boolean).join(" · ") || undefined}
        />
        <Stat label="专注" value={t.focus_seconds ? formatDuration(t.focus_seconds) : "—"} hint={t.pomos ? `${t.pomos} 个番茄` : undefined} />
        <Stat label="新建" value={t.created} />
        <Stat label="Agent" value={t.runs ? `${t.runs} 次` : "—"} />
      </div>
      {review.lists.length > 0 && (
        <ul className="grid grid-cols-1 gap-1.5">
          {review.lists.map((l) => (
            <li key={l.list_id} className="grid grid-cols-[6rem_1fr_2.5rem] items-center gap-2 text-xs">
              <span className="truncate text-muted-foreground">{l.name}</span>
              <span className="h-1.5 overflow-hidden rounded-full bg-muted">
                <span className="block h-full rounded-full bg-primary/70" style={{ width: `${(l.count / top) * 100}%` }} />
              </span>
              <span className="text-right tabular-nums">{l.count}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ItemRow({ item, onOpen }: { item: ReviewItem; onOpen: (id: string) => void }) {
  const Icon = ITEM_ICON[item.kind]
  return (
    <li>
      <button
        type="button"
        onClick={() => onOpen(item.task_id)}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent/60"
      >
        <Icon
          className={cn(
            "size-4 shrink-0",
            item.kind === "wont_do" ? "text-muted-foreground" : "text-emerald-600 dark:text-emerald-500",
          )}
        />
        <span className={cn("min-w-0 flex-1 truncate", item.kind === "wont_do" && "text-muted-foreground line-through")}>
          {item.title}
          {item.parent_title && <span className="text-muted-foreground"> · {item.parent_title}</span>}
        </span>
        <span className="max-w-28 shrink-0 truncate text-xs text-muted-foreground max-sm:hidden">{item.list_name}</span>
        <span className="w-10 shrink-0 text-right text-xs text-muted-foreground tabular-nums">
          {format(new Date(item.at), "HH:mm")}
        </span>
      </button>
    </li>
  )
}

function Day({ day, onOpen }: { day: ReviewDay; onOpen: (id: string) => void }) {
  const date = parseISO(day.date)
  const empty = !day.items.length && !day.focus.length && !day.runs.length
  const meta = [day.focus_seconds && `专注 ${formatDuration(day.focus_seconds)}`, day.created && `新建 ${day.created}`].filter(Boolean)
  return (
    <section className="grid grid-cols-1 gap-1">
      <header className="flex items-baseline gap-2 border-b pb-1.5">
        <h2 className="text-sm font-medium">{format(date, "EEEE M月d日", { locale: zhCN })}</h2>
        {isToday(date) && <span className="text-xs text-primary">今天</span>}
        <span className="ml-auto text-xs text-muted-foreground">{empty ? "没有记录" : meta.join(" · ")}</span>
      </header>
      {day.items.length > 0 && (
        <ul className="-mx-2">
          {day.items.map((item, i) => (
            <ItemRow key={`${item.task_id}-${i}`} item={item} onOpen={onOpen} />
          ))}
        </ul>
      )}
      {day.focus.length > 0 && (
        <div className="flex gap-2 px-0 py-1 text-xs text-muted-foreground">
          <TimerIcon className="mt-px size-3.5 shrink-0" />
          <span>
            {day.focus.map((f, i) => (
              <span key={f.task_id ?? "none"}>
                {i > 0 && " · "}
                {f.task_id ? (
                  <button type="button" className="hover:text-foreground hover:underline" onClick={() => onOpen(f.task_id!)}>
                    {f.title}
                  </button>
                ) : (
                  "未关联任务"
                )}{" "}
                {formatDuration(f.seconds)}
              </span>
            ))}
          </span>
        </div>
      )}
      {day.runs.map((run) => (
        <button
          key={run.id}
          type="button"
          onClick={() => onOpen(run.task_id)}
          className="-mx-2 flex items-start gap-2 rounded-md px-2 py-1.5 text-left text-xs hover:bg-accent/60"
        >
          <BotIcon className="mt-px size-3.5 shrink-0 text-muted-foreground" />
          <span className="min-w-0 flex-1">
            <span className="font-medium">{run.task_title}</span>
            {run.status !== "succeeded" && (
              <span className="ml-1.5 text-amber-600 dark:text-amber-500">{run.status === "failed" ? "失败" : "已取消"}</span>
            )}
            {run.summary && <span className="block truncate text-muted-foreground">{run.summary}</span>}
          </span>
        </button>
      ))}
    </section>
  )
}

/** What got done in a week (Monday first): closed tasks, repeat occurrences, focus and agent runs. */
export function ReviewPage() {
  // The week lives in the URL (?week=YYYY-MM-DD, any day of it) so a refresh stays put.
  const [params, setParams] = useSearchParams()
  const picked = params.get("week") ? parseISO(params.get("week")!) : null
  const start = monday(picked && !Number.isNaN(picked.getTime()) ? picked : new Date())
  const setStart = (next: Date) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev)
      if (isSameDay(next, monday(new Date()))) out.delete("week")
      else out.set("week", toDateString(next))
      return out
    })
  const end = addDays(start, 7)
  const { data: review, isLoading } = useReview(start, end)
  const [, select] = useSelectedTask()
  const current = monday(new Date())
  const isCurrent = isSameDay(start, current)
  const last = addDays(end, -1)
  const range = `${format(start, "M月d日")} – ${format(last, isSameMonth(start, last) ? "d日" : "M月d日")}`
  const label = isCurrent ? "本周" : isSameDay(start, addWeeks(current, -1)) ? "上周" : null
  const today = startOfDay(new Date())
  const days = (review?.days ?? []).filter((d) => !isAfter(parseISO(d.date), today))
  const nothing = review && !review.totals.done && !review.totals.repeat && !review.totals.wont_do && !review.totals.focus_seconds && !review.totals.runs

  const actions = (
    <>
      <span className="mr-1 text-sm tabular-nums">
        {label && <span className="mr-1.5 font-medium">{label}</span>}
        <span className="text-muted-foreground">{range}</span>
      </span>
      <Button variant="ghost" size="icon-sm" aria-label="上一周" onClick={() => setStart(addWeeks(start, -1))}>
        <ChevronLeftIcon />
      </Button>
      {!isCurrent && (
        <Button variant="outline" size="sm" onClick={() => setStart(current)}>
          本周
        </Button>
      )}
      <Button variant="ghost" size="icon-sm" aria-label="下一周" disabled={isCurrent} onClick={() => setStart(addWeeks(start, 1))}>
        <ChevronRightIcon />
      </Button>
    </>
  )

  return (
    <PageFrame title="回顾" actions={actions}>
      {isLoading || !review ? (
        <div className="grid grid-cols-1 gap-2 pt-2">
          <Skeleton className="h-16" />
          <Skeleton className="h-40" />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 pt-2">
          <Summary review={review} />
          <WeekReports start={start} />
          {nothing ? (
            <div className="py-10 text-center text-sm text-muted-foreground">{isCurrent ? "这周还没有记录" : "这周没有记录"}</div>
          ) : (
            days.map((day) => <Day key={day.date} day={day} onOpen={select} />)
          )}
        </div>
      )}
    </PageFrame>
  )
}
