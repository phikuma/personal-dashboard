import { useMemo, useState, type HTMLAttributes, type ReactNode } from "react"
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { restrictToVerticalAxis } from "@dnd-kit/modifiers"
import { CSS } from "@dnd-kit/utilities"
import { generateKeyBetween } from "fractional-indexing"

import { useLists } from "@/features/lists/api"
import { useMoveTask } from "@/features/tasks/api"
import { SectionHeader } from "@/features/tasks/section-header"
import { TaskRow } from "@/features/tasks/task-row"
import { buildTree, bySortKey, groupByDue, type TaskTree } from "@/features/tasks/tree"
import type { Section, Task } from "@/lib/api/types"

function useExpanded() {
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const toggle = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  return { isExpanded: (id: string) => expanded.has(id), toggle }
}

type RowOptions = {
  tree: TaskTree
  selectedId: string | null
  onSelect: (id: string) => void
  expanded: ReturnType<typeof useExpanded>
  listNames?: Map<string, string>
}

/** A task row followed by its (expanded) subtasks, recursively. */
function TaskBranch({
  task,
  depth,
  opts,
  rowProps,
}: {
  task: Task
  depth: number
  opts: RowOptions
  /** Extra props for this row only (drag listeners), not its subtasks. */
  rowProps?: Omit<HTMLAttributes<HTMLDivElement>, "onSelect">
}) {
  const kids = opts.tree.children.get(task.id) ?? []
  const open = opts.expanded.isExpanded(task.id)
  return (
    <>
      <TaskRow
        task={task}
        depth={depth}
        hasChildren={kids.length > 0}
        expanded={open}
        onToggleExpand={() => opts.expanded.toggle(task.id)}
        selected={opts.selectedId === task.id}
        onSelect={() => opts.onSelect(task.id)}
        listName={opts.listNames?.get(task.list_id)}
        {...rowProps}
      />
      {open && kids.map((kid) => <TaskBranch key={kid.id} task={kid} depth={depth + 1} opts={opts} />)}
    </>
  )
}

function GroupLabel({ children, count }: { children: ReactNode; count: number }) {
  return (
    <div className="flex items-center gap-2 px-2 pt-4 pb-1 text-xs font-medium text-muted-foreground">
      {children}
      <span className="font-normal">{count}</span>
    </div>
  )
}

type PlainProps = {
  tasks: Task[]
  selectedId: string | null
  onSelect: (id: string) => void
  /** "due" groups by date (overdue, today, tomorrow, …); "none" renders a flat list. */
  grouping?: "none" | "due"
  showListName?: boolean
  /** Keep the server order instead of sorting roots by sort_key (date views, completed). */
  keepOrder?: boolean
}

/** Read-only ordering: smart views, tags, completed, trash. */
export function PlainTaskList({ tasks, selectedId, onSelect, grouping = "none", showListName, keepOrder }: PlainProps) {
  const expanded = useExpanded()
  const { data: lists = [] } = useLists()
  const listNames = useMemo(
    () => (showListName ? new Map(lists.map((l) => [l.id, l.is_inbox ? "收集箱" : l.name])) : undefined),
    [lists, showListName],
  )

  if (grouping === "due") {
    return (
      <div>
        {groupByDue(tasks).map((group) => {
          const tree = buildTree(group.tasks, false)
          const opts = { tree, selectedId, onSelect, expanded, listNames }
          return (
            <section key={group.key}>
              <GroupLabel count={tree.roots.length}>{group.label}</GroupLabel>
              {tree.roots.map((task) => (
                <TaskBranch key={task.id} task={task} depth={0} opts={opts} />
              ))}
            </section>
          )
        })}
      </div>
    )
  }

  const tree = buildTree(tasks, !keepOrder)
  const opts = { tree, selectedId, onSelect, expanded, listNames }
  return (
    <div>
      {tree.roots.map((task) => (
        <TaskBranch key={task.id} task={task} depth={0} opts={opts} />
      ))}
    </div>
  )
}

type Item =
  | { type: "section"; id: string; sectionId: string | null; section?: Section; count: number }
  | { type: "task"; id: string; task: Task }

const sectionItemId = (sectionId: string | null) => `section:${sectionId ?? "none"}`

function SortableTask({ task, opts }: { task: Task; opts: RowOptions }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: task.id })
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={isDragging ? "opacity-40" : undefined}
    >
      <TaskBranch task={task} depth={0} opts={opts} rowProps={{ ...attributes, ...listeners }} />
    </div>
  )
}

function SortableSectionHeader({ item, collapsed, onToggle }: { item: Extract<Item, { type: "section" }>; collapsed: boolean; onToggle: () => void }) {
  const { setNodeRef, transform, transition } = useSortable({ id: item.id, disabled: true })
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Translate.toString(transform), transition }}>
      <SectionHeader section={item.section} count={item.count} collapsed={collapsed} onToggle={onToggle} />
    </div>
  )
}

type SortableProps = {
  tasks: Task[]
  sections: Section[]
  selectedId: string | null
  onSelect: (id: string) => void
}

/**
 * A list's open tasks, grouped by section, with drag-and-drop reordering. The rows form one
 * flat sortable sequence where section headers act as fixed separators: after a drop, the
 * nearest header above a task decides its section.
 */
export function SortableTaskList({ tasks, sections, selectedId, onSelect }: SortableProps) {
  const expanded = useExpanded()
  const moveTask = useMoveTask()
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  const [activeId, setActiveId] = useState<string | null>(null)

  const tree = useMemo(() => buildTree(tasks), [tasks])
  const opts: RowOptions = { tree, selectedId, onSelect, expanded }

  const rootsBySection = useMemo(() => {
    const map = new Map<string | null, Task[]>()
    for (const t of tree.roots) {
      const key = sections.some((s) => s.id === t.section_id) ? t.section_id : null
      map.set(key, [...(map.get(key) ?? []), t])
    }
    return map
  }, [tree, sections])

  const items = useMemo(() => {
    const out: Item[] = []
    const groups: { sectionId: string | null; section?: Section }[] = [
      { sectionId: null },
      ...sections.map((s) => ({ sectionId: s.id, section: s })),
    ]
    for (const g of groups) {
      const roots = rootsBySection.get(g.sectionId) ?? []
      const headerId = sectionItemId(g.sectionId)
      if (sections.length > 0) {
        out.push({ type: "section", id: headerId, sectionId: g.sectionId, section: g.section, count: roots.length })
      }
      if (!collapsed.has(headerId)) {
        for (const task of roots) out.push({ type: "task", id: task.id, task })
      }
    }
    return out
  }, [sections, rootsBySection, collapsed])

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 5 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )

  const onDragStart = (e: DragStartEvent) => setActiveId(String(e.active.id))

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setActiveId(null)
    if (!over || active.id === over.id) return
    const from = items.findIndex((i) => i.id === active.id)
    const to = items.findIndex((i) => i.id === over.id)
    if (from < 0 || to < 0) return
    const moved = arrayMove(items, from, to)
    const index = moved.findIndex((i) => i.id === active.id)
    const task = (moved[index] as Extract<Item, { type: "task" }>).task

    // Section = nearest header above; neighbors come from that section's full task list,
    // so collapsed sections still get a correct position.
    let sectionId: string | null = null
    let prev: Task | null = null
    for (let i = index - 1; i >= 0; i--) {
      const item = moved[i]
      if (item.type === "section") {
        sectionId = item.sectionId
        break
      }
      prev ??= item.task
    }
    const siblings = (rootsBySection.get(sectionId) ?? []).filter((t) => t.id !== task.id).sort(bySortKey)
    const next = prev ? (siblings[siblings.findIndex((t) => t.id === prev.id) + 1] ?? null) : (siblings[0] ?? null)

    moveTask.mutate({
      id: task.id,
      body: { section_id: sectionId, prev_id: prev?.id ?? null, next_id: prev ? null : (next?.id ?? null) },
      optimistic: {
        section_id: sectionId,
        sort_key: generateKeyBetween(prev?.sort_key ?? null, next?.sort_key ?? null),
      },
    })
  }

  const activeTask = activeId ? tasks.find((t) => t.id === activeId) : undefined

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      modifiers={[restrictToVerticalAxis]}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      onDragCancel={() => setActiveId(null)}
    >
      <SortableContext items={items.map((i) => i.id)} strategy={verticalListSortingStrategy}>
        {items.map((item) =>
          item.type === "section" ? (
            <SortableSectionHeader
              key={item.id}
              item={item}
              collapsed={collapsed.has(item.id)}
              onToggle={() =>
                setCollapsed((prev) => {
                  const next = new Set(prev)
                  if (next.has(item.id)) next.delete(item.id)
                  else next.add(item.id)
                  return next
                })
              }
            />
          ) : (
            <SortableTask key={item.id} task={item.task} opts={opts} />
          ),
        )}
      </SortableContext>
      <DragOverlay>{activeTask && <TaskRow task={activeTask} dragging />}</DragOverlay>
    </DndContext>
  )
}
