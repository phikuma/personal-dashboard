import { useMemo, useState } from "react"
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  closestCenter,
  pointerWithin,
  rectIntersection,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragOverEvent,
  type DragStartEvent,
} from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  horizontalListSortingStrategy,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { restrictToHorizontalAxis } from "@dnd-kit/modifiers"
import { CSS } from "@dnd-kit/utilities"
import { generateKeyBetween } from "fractional-indexing"
import { ChevronRightIcon, PlusIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { NameDialog } from "@/components/name-dialog"
import { Button } from "@/components/ui/button"
import { useCreateSection, useMoveSection } from "@/features/lists/api"
import { useCreateTask, useMoveTask } from "@/features/tasks/api"
import { SectionMenu } from "@/features/tasks/section-header"
import { TaskCard } from "@/features/tasks/task-card"
import { bySortKey } from "@/features/tasks/tree"
import type { Section, Task } from "@/lib/api/types"

/** Column id for tasks without a section. Real columns use the section id. */
const NONE = "none"

type Column = { id: string; section?: Section }
type Items = Record<string, string[]>
type DragData = { type: "column" } | { type: "body"; columnId: string } | { type: "task"; columnId: string }

const columnKey = (id: string) => `column:${id}`
const bodyKey = (id: string) => `body:${id}`
const dataOf = (x: { data: { current?: unknown } }) => x.data.current as DragData | undefined

/**
 * Columns only collide with columns. Cards look for the column under the pointer first, then
 * the closest card inside it, so empty columns and gaps between cards still accept drops.
 */
const collision: CollisionDetection = (args) => {
  const draggingColumn = dataOf(args.active)?.type === "column"
  const pool = args.droppableContainers.filter((c) => (dataOf(c)?.type === "column") === draggingColumn)
  if (draggingColumn) return closestCenter({ ...args, droppableContainers: pool })

  let hits = pointerWithin({ ...args, droppableContainers: pool })
  if (!hits.length) hits = rectIntersection({ ...args, droppableContainers: pool })
  const body = hits.map((h) => pool.find((c) => c.id === h.id)).find((c) => c && dataOf(c)?.type === "body")
  if (!body) return hits
  const columnId = (dataOf(body) as { columnId: string }).columnId
  const cards = pool.filter((c) => {
    const d = dataOf(c)
    return d?.type === "task" && d.columnId === columnId
  })
  return cards.length ? closestCenter({ ...args, droppableContainers: cards }) : [{ id: body.id }]
}

function SortableCard({
  task,
  columnId,
  selected,
  onSelect,
}: {
  task: Task
  columnId: string
  selected: boolean
  onSelect: () => void
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
    data: { type: "task", columnId } satisfies DragData,
  })
  return (
    <TaskCard
      ref={setNodeRef}
      task={task}
      selected={selected}
      onSelect={onSelect}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={cn(isDragging && "opacity-40")}
      {...attributes}
      {...listeners}
    />
  )
}

function ColumnQuickAdd({ listId, sectionId }: { listId: string; sectionId: string | null }) {
  const createTask = useCreateTask()
  const [title, setTitle] = useState("")
  return (
    <form
      className="mx-2 mb-2 flex h-8 items-center gap-2 rounded-md px-2 text-muted-foreground focus-within:bg-background focus-within:ring-2 focus-within:ring-ring/40"
      onSubmit={(e) => {
        e.preventDefault()
        const trimmed = title.trim()
        if (!trimmed) return
        createTask.mutate({ title: trimmed, list_id: listId, section_id: sectionId })
        setTitle("")
      }}
    >
      <PlusIcon className="size-4 shrink-0" />
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="添加任务"
        className="h-full min-w-0 flex-1 bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
      />
    </form>
  )
}

function DoneCards({ tasks, selectedId, onSelect }: { tasks: Task[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  if (!tasks.length) return null
  return (
    <div className="grid gap-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1 px-1 pt-1 text-xs text-muted-foreground hover:text-foreground"
      >
        <ChevronRightIcon className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        已完成 {tasks.length}
      </button>
      {open &&
        tasks.map((t) => (
          <TaskCard key={t.id} task={t} selected={selectedId === t.id} onSelect={() => onSelect(t.id)} />
        ))}
    </div>
  )
}

type ColumnProps = {
  listId: string
  column: Column
  taskIds: string[]
  tasksById: Map<string, Task>
  doneTasks: Task[]
  selectedId: string | null
  onSelect: (id: string) => void
}

function KanbanColumn({ listId, column, taskIds, tasksById, doneTasks, selectedId, onSelect }: ColumnProps) {
  const { setNodeRef, setActivatorNodeRef, attributes, listeners, transform, transition, isDragging } = useSortable({
    id: columnKey(column.id),
    data: { type: "column" } satisfies DragData,
    disabled: column.id === NONE,
  })
  const { setNodeRef: setBodyRef } = useDroppable({
    id: bodyKey(column.id),
    data: { type: "body", columnId: column.id } satisfies DragData,
  })

  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={cn(
        "flex max-h-full w-[85vw] shrink-0 snap-center flex-col rounded-xl bg-muted/60 sm:w-72",
        isDragging && "opacity-40",
      )}
    >
      <div
        ref={setActivatorNodeRef}
        {...attributes}
        {...listeners}
        className="group/column flex h-10 shrink-0 items-center gap-2 px-3 outline-none"
      >
        <span className="truncate text-sm font-medium">{column.section?.name ?? "未分组"}</span>
        <span className="text-xs text-muted-foreground">{taskIds.length}</span>
        {column.section && (
          <SectionMenu
            section={column.section}
            className="ml-auto opacity-0 group-hover/column:opacity-100 data-[state=open]:opacity-100 max-md:opacity-100"
          />
        )}
      </div>
      <ColumnQuickAdd listId={listId} sectionId={column.section?.id ?? null} />
      <div ref={setBodyRef} className="flex min-h-16 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
        <SortableContext items={taskIds} strategy={verticalListSortingStrategy}>
          {taskIds.map((id) => {
            const task = tasksById.get(id)
            return (
              task && (
                <SortableCard
                  key={id}
                  task={task}
                  columnId={column.id}
                  selected={selectedId === id}
                  onSelect={() => onSelect(id)}
                />
              )
            )
          })}
        </SortableContext>
        <DoneCards tasks={doneTasks} selectedId={selectedId} onSelect={onSelect} />
      </div>
    </div>
  )
}

type Props = {
  listId: string
  /** Open tasks of the list (subtasks are ignored: cards are top-level tasks). */
  tasks: Task[]
  doneTasks: Task[]
  sections: Section[]
  selectedId: string | null
  onSelect: (id: string) => void
}

export function KanbanBoard({ listId, tasks, doneTasks, sections, selectedId, onSelect }: Props) {
  const moveTask = useMoveTask()
  const moveSection = useMoveSection()
  const createSection = useCreateSection(listId)
  const [sectionDialogOpen, setSectionDialogOpen] = useState(false)
  const [active, setActive] = useState<{ type: "task" | "column"; id: string } | null>(null)
  // While a card is dragged across columns we track the columns' contents locally.
  const [dragItems, setDragItems] = useState<Items | null>(null)

  const columns: Column[] = useMemo(
    () => [{ id: NONE }, ...sections.map((s) => ({ id: s.id, section: s }))],
    [sections],
  )
  const columnOf = useMemo(() => {
    const ids = new Set(sections.map((s) => s.id))
    return (t: Task) => (t.section_id && ids.has(t.section_id) ? t.section_id : NONE)
  }, [sections])

  const roots = useMemo(() => tasks.filter((t) => !t.parent_id), [tasks])
  const tasksById = useMemo(() => new Map(roots.map((t) => [t.id, t])), [roots])
  const derived = useMemo(() => {
    const out: Items = Object.fromEntries(columns.map((c) => [c.id, [] as string[]]))
    for (const t of [...roots].sort(bySortKey)) out[columnOf(t)].push(t.id)
    return out
  }, [columns, roots, columnOf])
  const doneByColumn = useMemo(() => {
    const out: Record<string, Task[]> = {}
    for (const t of doneTasks.filter((t) => !t.parent_id)) (out[columnOf(t)] ??= []).push(t)
    return out
  }, [doneTasks, columnOf])

  const items = dragItems ?? derived
  const findColumn = (taskId: string) => Object.keys(items).find((c) => items[c].includes(taskId))

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 5 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const onDragStart = ({ active }: DragStartEvent) => {
    const type = dataOf(active)?.type === "column" ? "column" : "task"
    setActive({ type, id: String(active.id) })
    if (type === "task") setDragItems(derived)
  }

  const onDragOver = ({ active, over }: DragOverEvent) => {
    if (!over || dataOf(active)?.type !== "task") return
    const overData = dataOf(over)
    const from = findColumn(String(active.id))
    const to = overData?.type === "body" ? overData.columnId : findColumn(String(over.id))
    if (!from || !to || from === to) return
    setDragItems((prev) => {
      const cur = prev ?? derived
      const target = cur[to].filter((id) => id !== active.id)
      const overIndex = target.indexOf(String(over.id))
      const translated = active.rect.current.translated
      const below = translated && translated.top > over.rect.top + over.rect.height / 2
      const index = overIndex >= 0 ? overIndex + (below ? 1 : 0) : target.length
      target.splice(index, 0, String(active.id))
      return { ...cur, [from]: cur[from].filter((id) => id !== active.id), [to]: target }
    })
  }

  const finishTaskDrag = (taskId: string, overId: string | undefined) => {
    const column = findColumn(taskId)
    if (!column) return
    let ids = items[column]
    const from = ids.indexOf(taskId)
    const to = overId ? ids.indexOf(overId) : -1
    if (to >= 0 && to !== from) ids = arrayMove(ids, from, to)

    const index = ids.indexOf(taskId)
    const prev = tasksById.get(ids[index - 1])
    const next = tasksById.get(ids[index + 1])
    const task = tasksById.get(taskId)!
    const sectionId = column === NONE ? null : column
    const unchanged =
      columnOf(task) === column && derived[column][derived[column].indexOf(taskId) - 1] === prev?.id
    if (unchanged) return

    moveTask.mutate({
      id: taskId,
      body: { section_id: sectionId, prev_id: prev?.id ?? null, next_id: prev ? null : (next?.id ?? null) },
      optimistic: {
        section_id: sectionId,
        sort_key: generateKeyBetween(prev?.sort_key ?? null, next?.sort_key ?? null),
      },
    })
  }

  const finishColumnDrag = (activeKey: string, overKey: string) => {
    const keys = columns.map((c) => columnKey(c.id))
    const moved = arrayMove(columns, keys.indexOf(activeKey), keys.indexOf(overKey)).filter((c) => c.section)
    const index = moved.findIndex((c) => columnKey(c.id) === activeKey)
    if (index < 0) return
    const prev = moved[index - 1]?.section
    const next = moved[index + 1]?.section
    moveSection.mutate({
      id: moved[index].id,
      body: { prev_id: prev?.id ?? null, next_id: prev ? null : (next?.id ?? null) },
      listId,
      reordered: moved.map((c) => c.section!),
    })
  }

  const onDragEnd = ({ active: a, over }: DragEndEvent) => {
    if (active?.type === "task") finishTaskDrag(String(a.id), over ? String(over.id) : undefined)
    else if (over && a.id !== over.id) finishColumnDrag(String(a.id), String(over.id))
    setActive(null)
    setDragItems(null)
  }

  const onDragCancel = () => {
    setActive(null)
    setDragItems(null)
  }

  const activeTask = active?.type === "task" ? tasksById.get(active.id) : undefined
  const activeColumn = active?.type === "column" ? columns.find((c) => columnKey(c.id) === active.id) : undefined

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={collision}
      modifiers={active?.type === "column" ? [restrictToHorizontalAxis] : []}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDragEnd={onDragEnd}
      onDragCancel={onDragCancel}
    >
      <div
        className={cn(
          "flex h-full items-start gap-3 overflow-x-auto px-3 pb-4 sm:px-6",
          active ? "snap-none" : "max-sm:snap-x max-sm:snap-mandatory",
        )}
      >
        <SortableContext items={columns.map((c) => columnKey(c.id))} strategy={horizontalListSortingStrategy}>
          {columns.map((column) => (
            <KanbanColumn
              key={column.id}
              listId={listId}
              column={column}
              taskIds={items[column.id] ?? []}
              tasksById={tasksById}
              doneTasks={doneByColumn[column.id] ?? []}
              selectedId={selectedId}
              onSelect={onSelect}
            />
          ))}
        </SortableContext>
        <Button
          variant="ghost"
          className="w-[85vw] shrink-0 snap-center justify-start text-muted-foreground sm:w-72"
          onClick={() => setSectionDialogOpen(true)}
        >
          <PlusIcon />
          添加分组
        </Button>
      </div>
      <DragOverlay>
        {activeTask && <TaskCard task={activeTask} dragging className="w-[80vw] sm:w-[16.5rem]" />}
        {activeColumn && (
          <div className="flex h-10 w-[85vw] items-center gap-2 rounded-xl bg-muted px-3 shadow-lg sm:w-72">
            <span className="text-sm font-medium">{activeColumn.section?.name}</span>
            <span className="text-xs text-muted-foreground">{items[activeColumn.id]?.length ?? 0}</span>
          </div>
        )}
      </DragOverlay>
      <NameDialog
        open={sectionDialogOpen}
        onOpenChange={setSectionDialogOpen}
        title="添加分组"
        placeholder="分组名称"
        onSubmit={(name) => createSection.mutate({ name })}
      />
    </DndContext>
  )
}
