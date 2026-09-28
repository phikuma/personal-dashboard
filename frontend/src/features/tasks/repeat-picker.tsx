import { useState } from "react"

import { cn } from "@/lib/utils"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import {
  WEEKDAYS,
  WEEKDAY_LABELS,
  buildRule,
  describeRule,
  parseRule,
  repeatPresets,
  weekdayOf,
  type Freq,
  type RepeatSpec,
} from "@/lib/repeat"

export type RepeatDraft = { rule: string | null; from: "due" | "completion" }

const UNITS: { value: Freq; label: string }[] = [
  { value: "DAILY", label: "天" },
  { value: "WEEKLY", label: "周" },
  { value: "MONTHLY", label: "月" },
  { value: "YEARLY", label: "年" },
]

type Props = { date: Date; value: RepeatDraft; onChange: (value: RepeatDraft) => void }

/** Repeat rule editor for the date popover: presets, a custom "every N units" rule, and due/completion basis. */
export function RepeatPicker({ date, value, onChange }: Props) {
  const presets = repeatPresets(date)
  const preset = presets.find((p) => p.rule === value.rule)
  const [custom, setCustom] = useState(() => !!value.rule && !preset)
  const spec: RepeatSpec = parseRule(value.rule) ?? { freq: "DAILY", interval: 1, byday: [], bymonthday: null }
  const setSpec = (next: Partial<RepeatSpec>) => onChange({ ...value, rule: buildRule({ ...spec, ...next }) })

  const selected = !value.rule ? "none" : custom || !preset ? "custom" : value.rule
  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between gap-3">
        <Label className="font-normal">重复</Label>
        <Select
          value={selected}
          onValueChange={(v) => {
            if (v === "none") {
              setCustom(false)
              onChange({ rule: null, from: "due" })
            } else if (v === "custom") {
              setCustom(true)
              onChange({ ...value, rule: value.rule ?? "FREQ=DAILY" })
            } else {
              setCustom(false)
              onChange({ ...value, rule: v })
            }
          }}
        >
          <SelectTrigger size="sm" className="h-7 w-36">
            <SelectValue>{selected === "none" ? "不重复" : describeRule(value.rule)}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="none">不重复</SelectItem>
            {presets.map((p) => (
              <SelectItem key={p.rule} value={p.rule}>
                {p.label}
              </SelectItem>
            ))}
            <SelectItem value="custom">自定义…</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {selected === "custom" && (
        <div className="grid gap-2 rounded-md bg-muted/60 p-2">
          <div className="flex items-center gap-2 text-sm">
            每
            <Input
              type="number"
              min={1}
              max={99}
              value={spec.interval}
              onChange={(e) => setSpec({ interval: Math.max(1, Math.min(99, Number(e.target.value) || 1)) })}
              className="h-7 w-14"
            />
            <Select
              value={spec.freq}
              onValueChange={(freq) =>
                setSpec({
                  freq: freq as Freq,
                  byday: freq === "WEEKLY" ? [weekdayOf(date)] : [],
                  bymonthday: null,
                })
              }
            >
              <SelectTrigger size="sm" className="h-7 w-16">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {UNITS.map((u) => (
                  <SelectItem key={u.value} value={u.value}>
                    {u.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {spec.freq === "WEEKLY" && value.from === "due" && (
            <div className="flex gap-1">
              {WEEKDAYS.map((d) => {
                const on = spec.byday.includes(d)
                return (
                  <button
                    key={d}
                    type="button"
                    aria-pressed={on}
                    onClick={() => {
                      const byday = on ? spec.byday.filter((x) => x !== d) : [...spec.byday, d]
                      setSpec({ byday: byday.length ? byday : [d] })
                    }}
                    className={cn(
                      "flex size-7 items-center justify-center rounded-md text-xs",
                      on ? "bg-primary text-primary-foreground" : "bg-background hover:bg-accent",
                    )}
                  >
                    {WEEKDAY_LABELS[d]}
                  </button>
                )
              })}
            </div>
          )}
        </div>
      )}

      {value.rule && (
        <label className="flex items-center justify-between gap-3 text-sm">
          <span>
            按完成日期计算
            <span className="block text-xs text-muted-foreground">下一次从完成那天往后算</span>
          </span>
          <Switch
            checked={value.from === "completion"}
            onCheckedChange={(on) => {
              // Weekday lists don't make sense counted from completion: keep only the interval.
              const rule = on && spec.byday.length ? buildRule({ ...spec, byday: [] }) : value.rule
              onChange({ rule, from: on ? "completion" : "due" })
            }}
          />
        </label>
      )}
    </div>
  )
}
