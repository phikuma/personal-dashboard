import { CheckIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { priorityMeta } from "@/lib/priority"

type Props = {
  checked: boolean
  priority: number
  onCheckedChange: (checked: boolean) => void
  className?: string
}

/** Square checkbox whose border carries the task priority color, like Dida. */
export function TaskCheckbox({ checked, priority, onCheckedChange, className }: Props) {
  const meta = priorityMeta(priority)
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={checked ? "标记为未完成" : "标记为完成"}
      onClick={(e) => {
        e.stopPropagation()
        onCheckedChange(!checked)
      }}
      className={cn(
        "flex size-4 shrink-0 items-center justify-center rounded-[4px] border-[1.5px] transition-colors",
        checked ? "border-muted-foreground/50 bg-muted-foreground/50 text-background" : meta.className,
        !checked && priority > 0 && "bg-current/10",
        className,
      )}
    >
      {checked && <CheckIcon className="size-3" strokeWidth={3} />}
    </button>
  )
}
