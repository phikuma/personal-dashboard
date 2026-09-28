import { useState } from "react"
import { useDroppable } from "@dnd-kit/core"
import { format, isSameDay, isSameMonth, isToday } from "date-fns"
import { PlusIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { useListColor } from "@/features/calendar/colors"
import { EventChip } from "@/features/calendar/event-chip"
import { WEEKDAY_NAMES, comparePlaced, covers, monthDays, type DropTarget, type Placed } from "@/features/calendar/layout"
import { NewTaskPopover } from "@/features/calendar/new-task-popover"

const MAX_CHIPS = 3

type CellProps = {
  day: Date
  month: Date
  items: Placed[]
  selectedId: string | null
  onSelect: (id: string) => void
}

function DayCell({ day, month, items, selectedId, onSelect }: CellProps) {
  const { setNodeRef, isOver } = useDroppable({ id: `day:${day.getTime()}`, data: { type: "day", day } satisfies DropTarget })
  const color = useListColor()
  const [adding, setAdding] = useState(false)
  const visible = items.length > MAX_CHIPS + 1 ? items.slice(0, MAX_CHIPS) : items
  const hidden = items.length - visible.length
  const chip = (p: Placed) => (
    <EventChip key={p.key} placed={p} day={day} color={color(p.task.list_id)} selected={p.task.id === selectedId} onSelect={onSelect} />
  )

  return (
    <div
      ref={setNodeRef}
      data-day={format(day, "yyyy-MM-dd")}
      className={cn(
        "group/cell flex min-h-0 min-w-0 flex-col gap-0.5 border-t border-l p-1",
        !isSameMonth(day, month) && "bg-muted/30",
        isOver && "bg-primary/5",
      )}
    >
      <div className="flex h-5 items-center justify-between">
        <span
          className={cn(
            "flex size-5 items-center justify-center rounded-full text-xs tabular-nums",
            !isSameMonth(day, month) && "text-muted-foreground",
            isToday(day) && "bg-primary font-medium text-primary-foreground",
          )}
        >
          {format(day, "d")}
        </span>
        <NewTaskPopover
          day={day}
          open={adding}
          onOpenChange={setAdding}
          anchor={
            <button
              type="button"
              aria-label={`在 ${format(day, "M月d日")} 添加任务`}
              onClick={() => setAdding(true)}
              className={cn(
                "flex size-5 items-center justify-center rounded text-muted-foreground opacity-0 group-hover/cell:opacity-100 hover:bg-accent focus-visible:opacity-100",
                adding && "opacity-100",
              )}
            >
              <PlusIcon className="size-3.5" />
            </button>
          }
        />
      </div>
      <div className="flex min-h-0 flex-col gap-0.5 overflow-hidden">{visible.map(chip)}</div>
      {hidden > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <button type="button" className="rounded px-1 text-left text-xs text-muted-foreground hover:bg-accent">
              还有 {hidden} 项
            </button>
          </PopoverTrigger>
          <PopoverContent className="grid w-56 gap-1 p-2">
            <span className="text-xs text-muted-foreground">{format(day, "M月d日")}</span>
            {items.map(chip)}
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
}

type Props = { month: Date; placed: Placed[]; selectedId: string | null; onSelect: (id: string) => void }

export function MonthView({ month, placed, selectedId, onSelect }: Props) {
  const days = monthDays(month)
  return (
    <div className="flex h-full min-h-0 flex-col border-r border-b">
      <div className="grid grid-cols-7 text-center text-xs text-muted-foreground">
        {WEEKDAY_NAMES.map((d) => (
          <div key={d} className="py-1.5">
            周{d}
          </div>
        ))}
      </div>
      <div className="grid min-h-0 flex-1 grid-cols-7 grid-rows-6">
        {days.map((day) => (
          <DayCell
            key={day.getTime()}
            day={day}
            month={month}
            items={placed.filter((p) => covers(p, day)).sort(comparePlaced)}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        ))}
      </div>
    </div>
  )
}

type CompactProps = { month: Date; placed: Placed[]; selectedDay: Date; onSelectDay: (day: Date) => void }

/** Phone layout: dots per day; the chosen day's tasks are listed below the grid. */
export function CompactMonth({ month, placed, selectedDay, onSelectDay }: CompactProps) {
  const color = useListColor()
  return (
    <div className="grid grid-cols-7 gap-y-1 px-2 text-center">
      {WEEKDAY_NAMES.map((d) => (
        <div key={d} className="py-1 text-xs text-muted-foreground">
          {d}
        </div>
      ))}
      {monthDays(month).map((day) => {
        const items = placed.filter((p) => covers(p, day) && p.task.status === "open")
        const selected = isSameDay(day, selectedDay)
        return (
          <button
            key={day.getTime()}
            type="button"
            onClick={() => onSelectDay(day)}
            className="flex flex-col items-center gap-0.5 py-1"
          >
            <span
              className={cn(
                "flex size-8 items-center justify-center rounded-full text-sm tabular-nums",
                !isSameMonth(day, month) && "text-muted-foreground/60",
                isToday(day) && !selected && "text-primary font-semibold",
                selected && "bg-primary text-primary-foreground",
              )}
            >
              {format(day, "d")}
            </span>
            <span className="flex h-1.5 gap-0.5">
              {items.slice(0, 3).map((p) => (
                <span key={p.key} className="size-1.5 rounded-full" style={{ backgroundColor: color(p.task.list_id) }} />
              ))}
            </span>
          </button>
        )
      })}
    </div>
  )
}
