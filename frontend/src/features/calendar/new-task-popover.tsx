import { useState, type ReactNode } from "react"
import { format } from "date-fns"
import { toast } from "sonner"

import { dayLabel, toDateString } from "@/lib/dates"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { useCreateTask } from "@/features/tasks/api"

const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone

type Props = {
  /** Local day; with `at`, a timed task at that moment. */
  day: Date
  at?: Date
  open: boolean
  onOpenChange: (open: boolean) => void
  anchor: ReactNode
}

/** Title input anchored to a calendar cell or time slot; Enter creates the task there. */
export function NewTaskPopover({ day, at, open, onOpenChange, anchor }: Props) {
  const [title, setTitle] = useState("")
  const createTask = useCreateTask()

  const submit = () => {
    const trimmed = title.trim()
    if (!trimmed) return
    createTask.mutate(
      at
        ? { title: trimmed, is_all_day: false, due_at: at.toISOString(), timezone: localTimezone }
        : { title: trimmed, is_all_day: true, due_date: toDateString(day) },
      { onError: (err) => toast.error(err.message) },
    )
    setTitle("")
    onOpenChange(false)
  }

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverAnchor asChild>{anchor}</PopoverAnchor>
      <PopoverContent className="w-64 p-2" onOpenAutoFocus={(e) => e.preventDefault()}>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
          className="grid gap-1.5"
        >
          <span className="text-xs text-muted-foreground">
            {dayLabel(day)}
            {at && ` ${format(at, "HH:mm")}`}
          </span>
          <input
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="新任务，回车保存"
            enterKeyHint="done"
            className="h-8 rounded-md border bg-transparent px-2 text-sm outline-none focus:ring-2 focus:ring-ring/40"
          />
        </form>
      </PopoverContent>
    </Popover>
  )
}
