import { useMemo, useState, type ReactNode } from "react"
import { addDays } from "date-fns"
import { toast } from "sonner"
import { BotIcon, CalendarIcon, FlagIcon, HashIcon, ListIcon, PlusIcon, RepeatIcon, XIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { dayLabel, toDateString } from "@/lib/dates"
import { priorityMeta } from "@/lib/priority"
import { parseQuickAdd, tokenKey, type QuickParse, type Token } from "@/lib/quick-parse"
import { describeRule } from "@/lib/repeat"
import { useRefine } from "@/features/agent/api"
import { useLists } from "@/features/lists/api"
import { useCreateTag, useTags } from "@/features/tags/api"
import { useCreateTask, type TaskScope } from "@/features/tasks/api"
import type { TaskCreate } from "@/lib/api/types"

const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone

/** Defaults for a task created from a given page, so it shows up where it was typed. */
function defaultsFor(scope: TaskScope): Omit<TaskCreate, "title"> {
  const today = new Date()
  switch (scope.kind) {
    case "list":
      return { list_id: scope.listId }
    case "tag":
      return { tag_ids: [scope.tagId] }
    case "view":
      if (scope.view === "today" || scope.view === "next7") {
        return { is_all_day: true, due_date: toDateString(today) }
      }
      if (scope.view === "tomorrow") return { is_all_day: true, due_date: toDateString(addDays(today, 1)) }
      return {}
  }
}

/** Parsed values override the page defaults. */
function toCreate(parse: QuickParse, defaults: Omit<TaskCreate, "title">, tagIds: string[]): TaskCreate {
  const body: TaskCreate = { ...defaults, title: parse.title }
  if (parse.date) {
    delete body.due_date
    if (parse.time) {
      const at = new Date(parse.date)
      at.setHours(parse.time.h, parse.time.m, 0, 0)
      Object.assign(body, { is_all_day: false, due_at: at.toISOString(), timezone: localTimezone })
    } else {
      Object.assign(body, { is_all_day: true, due_date: toDateString(parse.date) })
    }
  }
  if (parse.repeat) Object.assign(body, { repeat_rule: parse.repeat, repeat_from: "due" })
  if (parse.priority !== null) body.priority = parse.priority
  if (parse.listId) body.list_id = parse.listId
  if (tagIds.length) body.tag_ids = [...new Set([...(defaults.tag_ids ?? []), ...tagIds])]
  // "@agent" on a repeating task means a scheduled agent job, not a one-off analysis.
  if (parse.agent && parse.repeat) body.assignee = "agent"
  return body
}

function Chip({ icon, children, onRemove }: { icon: ReactNode; children: ReactNode; onRemove: () => void }) {
  return (
    <span className="flex h-6 items-center gap-1 rounded-md bg-primary/10 pr-0.5 pl-1.5 text-xs text-primary [&_svg]:size-3">
      {icon}
      {children}
      <button
        type="button"
        aria-label="取消识别"
        onClick={onRemove}
        className="flex size-4 items-center justify-center rounded-sm opacity-60 hover:bg-primary/15 hover:opacity-100"
      >
        <XIcon />
      </button>
    </span>
  )
}

export function QuickAdd({ scope, placeholder }: { scope: TaskScope; placeholder: string }) {
  const [text, setText] = useState("")
  const [ignored, setIgnored] = useState<Set<string>>(() => new Set())
  const { data: lists = [] } = useLists()
  const { data: tags = [] } = useTags()
  const createTask = useCreateTask()
  const createTag = useCreateTag()
  const refine = useRefine()

  const parse = useMemo(() => parseQuickAdd(text, { lists, ignored }), [text, lists, ignored])
  const ignore = (token: Token) => setIgnored((prev) => new Set(prev).add(tokenKey(token)))

  const submit = async () => {
    if (!parse.title) return
    const snapshot = parse
    setText("")
    setIgnored(new Set())
    try {
      const byName = new Map(tags.map((t) => [t.name, t.id]))
      const tagIds = await Promise.all(
        snapshot.tags.map(async (name) => byName.get(name) ?? (await createTag.mutateAsync({ name })).id),
      )
      const task = await createTask.mutateAsync(toCreate(snapshot, defaultsFor(scope), tagIds))
      if (snapshot.agent && !snapshot.repeat) refine.mutate(task.id, { onError: (err) => toast.error(err.message) })
    } catch (err) {
      toast.error((err as Error).message)
    }
  }

  const chip = (token: Token): ReactNode => {
    const remove = () => ignore(token)
    switch (token.kind) {
      case "date":
      case "time": {
        // One chip for the date and time together, shown at the first of the two.
        const first = parse.tokens.find((t) => t.kind === "date" || t.kind === "time")
        if (token !== first || !parse.date) return null
        const label = dayLabel(parse.date) + (parse.time ? ` ${parse.time.h}:${String(parse.time.m).padStart(2, "0")}` : "")
        const removeAll = () =>
          setIgnored((prev) => {
            const next = new Set(prev)
            for (const t of parse.tokens) if (t.kind === "date" || t.kind === "time") next.add(tokenKey(t))
            return next
          })
        return (
          <Chip key="when" icon={<CalendarIcon />} onRemove={removeAll}>
            {label}
          </Chip>
        )
      }
      case "repeat":
        return (
          <Chip key={token.start} icon={<RepeatIcon />} onRemove={remove}>
            {describeRule(parse.repeat)}
          </Chip>
        )
      case "tag":
        return (
          <Chip key={token.start} icon={<HashIcon />} onRemove={remove}>
            {token.text.slice(1)}
          </Chip>
        )
      case "priority":
        return (
          <Chip key={token.start} icon={<FlagIcon />} onRemove={remove}>
            {priorityMeta(parse.priority ?? 0).label}
          </Chip>
        )
      case "list":
        return (
          <Chip key={token.start} icon={<ListIcon />} onRemove={remove}>
            {lists.find((l) => l.id === parse.listId)?.name}
          </Chip>
        )
      case "agent":
        return (
          <Chip key={token.start} icon={<BotIcon />} onRemove={remove}>
            {parse.repeat ? "Agent 定时执行" : "Agent 完善"}
          </Chip>
        )
    }
  }

  return (
    <form
      className="mb-2 rounded-lg bg-muted/60 px-3 focus-within:bg-background focus-within:ring-2 focus-within:ring-ring/40"
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
    >
      <div className="flex h-10 items-center gap-2">
        <PlusIcon className="size-4 text-muted-foreground" />
        <input
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            if (!e.target.value) setIgnored(new Set())
          }}
          placeholder={placeholder}
          enterKeyHint="done"
          className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
        />
      </div>
      {parse.tokens.length > 0 && (
        <div className={cn("flex flex-wrap items-center gap-1.5 pb-2 pl-6")}>
          {parse.tokens.map(chip)}
          {!parse.title && <span className="text-xs text-muted-foreground">还缺标题</span>}
        </div>
      )}
    </form>
  )
}
