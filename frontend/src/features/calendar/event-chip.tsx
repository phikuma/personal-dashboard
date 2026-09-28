import type { CSSProperties } from "react"
import { useDraggable } from "@dnd-kit/core"
import { format } from "date-fns"
import { RepeatIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { chipStyle } from "@/features/calendar/colors"
import type { Placed } from "@/features/calendar/layout"

export type ChipDrag = { placed: Placed; fromDay: Date }

type Props = {
  placed: Placed
  day: Date
  color: string
  selected?: boolean
  onSelect: (id: string) => void
  /** Timed-grid blocks fill their positioned box; short ones use a single line. */
  block?: "tall" | "short"
  style?: CSSProperties
  className?: string
}

/** A task on the calendar. Real entries drag to reschedule; projected occurrences don't. */
export function EventChip({ placed, day, color, selected, onSelect, block, style, className }: Props) {
  const { task, projected } = placed
  const { setNodeRef, attributes, listeners, isDragging } = useDraggable({
    id: `${placed.key}@${day.getTime()}`,
    data: { placed, fromDay: day } satisfies ChipDrag,
    disabled: projected,
  })
  const done = task.status !== "open"
  const tall = block === "tall"
  const time = placed.start && !tall ? format(placed.start, "HH:mm") : null

  return (
    <button
      ref={setNodeRef}
      type="button"
      {...attributes}
      {...listeners}
      onClick={(e) => {
        e.stopPropagation()
        onSelect(task.id)
      }}
      title={projected ? `${task.title}（以后的重复）` : task.title}
      style={{ ...chipStyle(color), ...style }}
      className={cn(
        "flex min-w-0 items-center gap-1 rounded-sm border-l-2 px-1 text-left text-xs leading-5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
        tall ? "flex-col items-stretch overflow-hidden py-0.5" : block ? "overflow-hidden" : "h-5 w-full",
        projected && "opacity-50",
        done && "text-muted-foreground line-through",
        selected && "ring-2 ring-ring/60",
        isDragging && "opacity-30",
        !projected && "cursor-grab active:cursor-grabbing",
        className,
      )}
    >
      {tall ? (
        <>
          <span className="truncate font-medium">{task.title}</span>
          {placed.start && placed.end && (
            <span className="truncate text-[10px] text-muted-foreground">
              {format(placed.start, "HH:mm")}–{format(placed.end, "HH:mm")}
            </span>
          )}
        </>
      ) : (
        <>
          {time && <span className="shrink-0 tabular-nums text-muted-foreground">{time}</span>}
          <span className="min-w-0 truncate">{task.title}</span>
          {task.repeat_rule && <RepeatIcon className="size-3 shrink-0 opacity-60" />}
        </>
      )}
    </button>
  )
}
