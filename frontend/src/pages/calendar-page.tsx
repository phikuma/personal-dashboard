import { useMemo, useState } from "react"
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  pointerWithin,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core"
import {
  addDays,
  addMinutes,
  addMonths,
  addWeeks,
  differenceInCalendarDays,
  format,
  isSameMonth,
  startOfDay,
  startOfWeek,
} from "date-fns"
import { toast } from "sonner"
import { ChevronLeftIcon, ChevronRightIcon, PlusIcon } from "lucide-react"

import { dayLabel } from "@/lib/dates"
import { Button } from "@/components/ui/button"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useMediaQuery } from "@/hooks/use-media-query"
import { useCalendar, usePatchCalendar } from "@/features/calendar/api"
import { chipStyle, useListColor } from "@/features/calendar/colors"
import type { ChipDrag } from "@/features/calendar/event-chip"
import {
  HOUR,
  allDayPatch,
  comparePlaced,
  covers,
  monthDays,
  place,
  shiftPatch,
  timeColumnId,
  timedPatch,
  type DropTarget,
  type Placed,
} from "@/features/calendar/layout"
import { CompactMonth, MonthView } from "@/features/calendar/month-view"
import { NewTaskPopover } from "@/features/calendar/new-task-popover"
import { WeekView } from "@/features/calendar/week-view"
import { useUpdateTask } from "@/features/tasks/api"
import { PlainTaskList } from "@/features/tasks/task-list"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { Task, TaskUpdate } from "@/lib/api/types"
import { PageFrame } from "@/pages/task-page"

type Mode = "month" | "week"
const MODE_KEY = "calendar-mode"

function storedMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "week" ? "week" : "month"
  } catch {
    return "month"
  }
}

/** The patch for dropping a chip on a target, or null when nothing changes. */
function dropPatch({ placed, fromDay }: ChipDrag, target: DropTarget, draggedTop: number | undefined): TaskUpdate | null {
  const { task } = placed
  if (target.type === "day" || (target.type === "allday" && placed.allDay)) {
    const days = differenceInCalendarDays(target.day, fromDay)
    return days ? shiftPatch(task, days) : null
  }
  if (target.type === "allday") return allDayPatch(task, target.day, fromDay)
  const column = document.getElementById(timeColumnId(target.day))
  if (!column || draggedTop === undefined) return null
  const quarters = Math.round(((draggedTop - column.getBoundingClientRect().top) / HOUR) * 4)
  const at = addMinutes(startOfDay(target.day), Math.min(Math.max(quarters, 0), 95) * 15)
  if (!placed.allDay && placed.start?.getTime() === at.getTime()) return null
  return timedPatch(task, at)
}

export function CalendarPage() {
  const wide = useMediaQuery("(min-width: 768px)")
  const [mode, setMode] = useState<Mode>(storedMode)
  const [anchor, setAnchor] = useState(() => startOfDay(new Date()))
  const [selectedDay, setSelectedDay] = useState(() => startOfDay(new Date()))
  const [adding, setAdding] = useState(false)
  const [dragging, setDragging] = useState<Placed | null>(null)
  const [selectedId, select] = useSelectedTask()
  const updateTask = useUpdateTask()
  const patchCalendar = usePatchCalendar()
  const color = useListColor()

  const view: Mode = wide ? mode : "month"
  const start = view === "month" ? monthDays(anchor)[0] : startOfWeek(anchor, { weekStartsOn: 1 })
  const end = addDays(start, view === "month" ? 42 : 7)
  const { data: entries = [] } = useCalendar(start, end)
  const placed = useMemo(() => entries.flatMap((e) => place(e) ?? []), [entries])

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 5 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
    useSensor(KeyboardSensor),
  )

  const step = (n: number) => {
    const next = view === "month" ? addMonths(anchor, n) : addWeeks(anchor, n)
    setAnchor(next)
    if (!wide) setSelectedDay(isSameMonth(next, new Date()) ? startOfDay(new Date()) : next)
  }
  const goToday = () => {
    setAnchor(startOfDay(new Date()))
    setSelectedDay(startOfDay(new Date()))
  }
  const changeMode = (next: Mode) => {
    setMode(next)
    try {
      localStorage.setItem(MODE_KEY, next)
    } catch {
      // Not remembered; fine.
    }
  }

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setDragging(null)
    if (!over) return
    const drag = active.data.current as ChipDrag
    const patch = dropPatch(drag, over.data.current as DropTarget, active.rect.current.translated?.top)
    if (!patch) return
    patchCalendar(drag.placed.task.id, patch as Partial<Task>)
    updateTask.mutate({ id: drag.placed.task.id, body: patch }, { onError: (err) => toast.error(err.message) })
  }

  const title =
    view === "month"
      ? format(anchor, "yyyy年M月")
      : `${format(start, "M月d日")} – ${format(addDays(end, -1), isSameMonth(start, addDays(end, -1)) ? "d日" : "M月d日")}`

  const actions = (
    <>
      <span className="mr-1 text-sm font-medium tabular-nums">{title}</span>
      <Button variant="ghost" size="icon-sm" aria-label="上一页" onClick={() => step(-1)}>
        <ChevronLeftIcon />
      </Button>
      <Button variant="outline" size="sm" onClick={goToday}>
        今天
      </Button>
      <Button variant="ghost" size="icon-sm" aria-label="下一页" onClick={() => step(1)}>
        <ChevronRightIcon />
      </Button>
      {wide && (
        <ToggleGroup
          type="single"
          size="sm"
          variant="outline"
          value={mode}
          onValueChange={(v) => v && changeMode(v as Mode)}
          className="ml-1"
        >
          <ToggleGroupItem value="month" className="px-2.5">
            月
          </ToggleGroupItem>
          <ToggleGroupItem value="week" className="px-2.5">
            周
          </ToggleGroupItem>
        </ToggleGroup>
      )}
    </>
  )

  if (!wide) {
    const dayTasks = placed.filter((p) => covers(p, selectedDay)).sort(comparePlaced)
    return (
      <PageFrame title="日历" actions={actions} fullBleed>
        <div className="h-full overflow-y-auto pb-24">
          <CompactMonth month={anchor} placed={placed} selectedDay={selectedDay} onSelectDay={setSelectedDay} />
          <div className="mt-2 border-t px-3 pt-3">
            <div className="mb-1 flex items-center justify-between px-2">
              <span className="text-sm font-medium">{dayLabel(selectedDay)}</span>
              <NewTaskPopover
                day={selectedDay}
                open={adding}
                onOpenChange={setAdding}
                anchor={
                  <Button variant="ghost" size="icon-sm" aria-label="添加任务" onClick={() => setAdding(true)}>
                    <PlusIcon />
                  </Button>
                }
              />
            </div>
            {dayTasks.length ? (
              <PlainTaskList tasks={dayTasks.map((p) => p.task)} selectedId={selectedId} onSelect={select} showListName keepOrder />
            ) : (
              <p className="py-8 text-center text-sm text-muted-foreground">这天没有任务</p>
            )}
          </div>
        </div>
      </PageFrame>
    )
  }

  return (
    <PageFrame title="日历" actions={actions} fullBleed>
      <DndContext
        sensors={sensors}
        collisionDetection={pointerWithin}
        onDragStart={({ active }: DragStartEvent) => setDragging((active.data.current as ChipDrag).placed)}
        onDragCancel={() => setDragging(null)}
        onDragEnd={onDragEnd}
      >
        <div className="h-full px-3 pb-3">
          {view === "month" ? (
            <MonthView month={anchor} placed={placed} selectedId={selectedId} onSelect={select} />
          ) : (
            <WeekView weekStart={start} placed={placed} selectedId={selectedId} onSelect={select} />
          )}
        </div>
        <DragOverlay dropAnimation={null}>
          {dragging && (
            <div
              style={chipStyle(color(dragging.task.list_id))}
              className="h-5 max-w-48 truncate rounded-sm border-l-2 bg-background px-1 text-xs leading-5 shadow-md"
            >
              {dragging.task.title}
            </div>
          )}
        </DragOverlay>
      </DndContext>
    </PageFrame>
  )
}
