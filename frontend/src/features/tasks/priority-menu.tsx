import { FlagIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { PRIORITIES, priorityMeta, type Priority } from "@/lib/priority"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

type Props = { value: Priority; onChange: (value: Priority) => void; disabled?: boolean }

export function PriorityMenu({ value, onChange, disabled }: Props) {
  const current = priorityMeta(value)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" disabled={disabled} aria-label={current.label} title={current.label}>
          <FlagIcon className={cn(current.className, value > 0 && "fill-current")} />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {PRIORITIES.map((p) => (
          <DropdownMenuItem key={p.value} onSelect={() => onChange(p.value)}>
            <FlagIcon className={cn(p.className, p.value > 0 && "fill-current")} />
            {p.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
