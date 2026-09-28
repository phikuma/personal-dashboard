import { CheckIcon } from "lucide-react"

import { cn } from "@/lib/utils"

export const PALETTE = [
  "#ef4444",
  "#f97316",
  "#eab308",
  "#22c55e",
  "#14b8a6",
  "#3b82f6",
  "#6366f1",
  "#a855f7",
  "#ec4899",
  "#78716c",
]

type Props = { value: string | null; onChange: (color: string | null) => void }

export function ColorPicker({ value, onChange }: Props) {
  return (
    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        aria-label="无颜色"
        onClick={() => onChange(null)}
        className={cn(
          "size-6 rounded-full border border-dashed",
          value === null && "ring-2 ring-ring ring-offset-2 ring-offset-background",
        )}
      />
      {PALETTE.map((color) => (
        <button
          key={color}
          type="button"
          aria-label={color}
          onClick={() => onChange(color)}
          className="flex size-6 items-center justify-center rounded-full text-white"
          style={{ backgroundColor: color }}
        >
          {value === color && <CheckIcon className="size-3.5" strokeWidth={3} />}
        </button>
      ))}
    </div>
  )
}
