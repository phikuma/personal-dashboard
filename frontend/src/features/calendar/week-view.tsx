import { useEffect, useRef, useState } from "react"
import { useDroppable } from "@dnd-kit/core"
import { addDays, addMinutes, differenceInMinutes, format, isToday, startOfDay } from "date-fns"

import { cn } from "@/lib/utils"
import { useListColor } from "@/features/calendar/colors"
import { EventChip } from "@/features/calendar/event-chip"
import {
  HOUR,
  WEEKDAY_NAMES,
  comparePlaced,
  covers,
  lanes,
  multiDay,
  timeColumnId,
  type DropTarget,
  type Placed,
} from "@/features/calendar/layout"
import { NewTaskPopover } from "@/features/calendar/new-task-popover"

function useNow() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 60_000)
    return () => clearInterval(id)
  }, [])
  return now
}

type ColumnProps = {
  day: Date
  events: Placed[]
  selectedId: string | null
  onSelect: (id: string) => void
  now: Date
}

function AllDayCell({ day, events, selectedId, onSelect }: Omit<ColumnProps, "now">) {
  const { setNodeRef, isOver } = useDroppable({ id: `allday:${day.getTime()}`, data: { type: "allday", day } satisfies DropTarget })
  const color = useListColor()
  return (
    <div ref={setNodeRef} className={cn("flex min-w-0 flex-col gap-0.5 border-l p-0.5", isOver && "bg-primary/5")}>
      {events.map((p) => (
        <EventChip key={p.key} placed={p} day={day} color={color(p.task.list_id)} selected={p.task.id === selectedId} onSelect={onSelect} />
      ))}
    </div>
  )
}

function TimeColumn({ day, events, selectedId, onSelect, now }: ColumnProps) {
  const { setNodeRef, isOver } = useDroppable({ id: `time:${day.getTime()}`, data: { type: "time", day } satisfies DropTarget })
  const color = useListColor()
  const [draft, setDraft] = useState<number | null>(null)
  const layout = lanes(events)
  const dayStart = startOfDay(day)

  return (
    <div
      ref={setNodeRef}
      id={timeColumnId(day)}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return
        setDraft(Math.floor((e.nativeEvent.offsetY / HOUR) * 2) * 30)
      }}
      className={cn(
        "relative border-l bg-[linear-gradient(to_bottom,var(--border)_1px,transparent_1px)] bg-size-[100%_48px]",
        isOver && "bg-primary/5",
      )}
    >
      {events.map((p) => {
        const [lane, count] = layout.get(p.key) ?? [0, 1]
        const top = (Math.max(0, differenceInMinutes(p.start!, dayStart)) / 60) * HOUR
        const minutes = Math.max(differenceInMinutes(p.end!, p.start!), 20)
        const height = Math.min((minutes / 60) * HOUR, 24 * HOUR - top) - 1
        return (
          <EventChip
            key={p.key}
            placed={p}
            day={day}
            block={height >= 36 ? "tall" : "short"}
            color={color(p.task.list_id)}
            selected={p.task.id === selectedId}
            onSelect={onSelect}
            className="absolute"
            style={{
              top,
              height,
              left: `calc(${(lane / count) * 100}% + 1px)`,
              width: `calc(${100 / count}% - 2px)`,
            }}
          />
        )
      })}
      {isToday(day) && (
        <div
          className="pointer-events-none absolute inset-x-0 z-10 h-px bg-red-500"
          style={{ top: (differenceInMinutes(now, dayStart) / 60) * HOUR }}
        >
          <span className="absolute -top-1 -left-1 size-2 rounded-full bg-red-500" />
        </div>
      )}
      {draft !== null && (
        <NewTaskPopover
          day={day}
          at={addMinutes(dayStart, draft)}
          open
          onOpenChange={(open) => !open && setDraft(null)}
          anchor={<div className="absolute inset-x-0.5 h-6 rounded-sm bg-primary/15" style={{ top: (draft / 60) * HOUR }} />}
        />
      )}
    </div>
  )
}

type Props = { weekStart: Date; placed: Placed[]; selectedId: string | null; onSelect: (id: string) => void }

export function WeekView({ weekStart, placed, selectedId, onSelect }: Props) {
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i))
  const scrollRef = useRef<HTMLDivElement>(null)
  const now = useNow()

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 7.5 * HOUR
  }, [])

  const allDay = (day: Date) => placed.filter((p) => covers(p, day) && (p.allDay || multiDay(p))).sort(comparePlaced)
  const timed = (day: Date) => placed.filter((p) => !p.allDay && !multiDay(p) && covers(p, day))
  const grid = "grid grid-cols-[3rem_repeat(7,minmax(0,1fr))]"

  return (
    <div className="flex h-full min-h-0 flex-col border-r border-b">
      <div className={cn(grid, "text-center")}>
        <div />
        {days.map((day, i) => (
          <div key={day.getTime()} className="border-l py-1.5">
            <div className="text-xs text-muted-foreground">周{WEEKDAY_NAMES[i]}</div>
            <div
              className={cn(
                "mx-auto flex size-7 items-center justify-center rounded-full text-sm tabular-nums",
                isToday(day) && "bg-primary font-medium text-primary-foreground",
              )}
            >
              {format(day, "d")}
            </div>
          </div>
        ))}
      </div>
      <div className={cn(grid, "max-h-32 min-h-8 overflow-y-auto border-t")}>
        <div className="pt-1 pr-1 text-right text-[10px] text-muted-foreground">全天</div>
        {days.map((day) => (
          <AllDayCell key={day.getTime()} day={day} events={allDay(day)} selectedId={selectedId} onSelect={onSelect} />
        ))}
      </div>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto border-t">
        <div className={grid} style={{ height: 24 * HOUR }}>
          <div className="relative">
            {Array.from({ length: 23 }, (_, h) => (
              <span
                key={h}
                className="absolute right-1 -translate-y-1/2 text-[10px] text-muted-foreground tabular-nums"
                style={{ top: (h + 1) * HOUR }}
              >
                {String(h + 1).padStart(2, "0")}:00
              </span>
            ))}
          </div>
          {days.map((day) => (
            <TimeColumn key={day.getTime()} day={day} events={timed(day)} selectedId={selectedId} onSelect={onSelect} now={now} />
          ))}
        </div>
      </div>
    </div>
  )
}
