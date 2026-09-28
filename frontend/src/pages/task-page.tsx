import { useState, type ReactNode } from "react"
import { useParams } from "react-router"
import { ChevronRightIcon, ListIcon, ListPlusIcon, SquareKanbanIcon, Trash2Icon } from "lucide-react"

import { cn } from "@/lib/utils"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { NameDialog } from "@/components/name-dialog"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useMediaQuery } from "@/hooks/use-media-query"
import { useCreateSection, useLists, useSections, useUpdateList } from "@/features/lists/api"
import { useTags } from "@/features/tags/api"
import { useEmptyTrash, useTasks, type SmartView, type TaskScope } from "@/features/tasks/api"
import { KanbanBoard } from "@/features/tasks/kanban-board"
import { TaskCard } from "@/features/tasks/task-card"
import { QuickAdd } from "@/features/tasks/quick-add"
import { TaskDetail } from "@/features/tasks/task-detail"
import { PlainTaskList, SortableTaskList } from "@/features/tasks/task-list"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import type { TaskList } from "@/lib/api/types"

export function DetailPane() {
  const [selectedId, select] = useSelectedTask()
  const wide = useMediaQuery("(min-width: 1024px)")

  if (wide) {
    return selectedId ? (
      <aside className="w-[400px] shrink-0 border-l xl:w-[440px]">
        <TaskDetail taskId={selectedId} />
      </aside>
    ) : null
  }
  return (
    <Sheet open={!!selectedId} onOpenChange={(open) => !open && select(null)}>
      <SheetContent side="right" showCloseButton={false} className="gap-0 p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-md">
        <SheetTitle className="sr-only">任务详情</SheetTitle>
        {selectedId && <TaskDetail taskId={selectedId} />}
      </SheetContent>
    </Sheet>
  )
}

type FrameProps = {
  title: string
  count?: number
  actions?: ReactNode
  /** Board layouts scroll themselves and use the full width. */
  fullBleed?: boolean
  children: ReactNode
}

export function PageFrame({ title, count, actions, fullBleed, children }: FrameProps) {
  return (
    <div className="flex h-full min-h-0">
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-2 px-3">
          <SidebarTrigger />
          <h1 className="truncate text-base font-semibold">{title}</h1>
          {!!count && <span className="text-sm text-muted-foreground">{count}</span>}
          <div className="ml-auto flex items-center gap-1">{actions}</div>
        </header>
        {fullBleed ? (
          <div className="min-h-0 flex-1">{children}</div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto max-w-3xl px-3 pb-24 sm:px-6">{children}</div>
          </div>
        )}
      </div>
      <DetailPane />
    </div>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return <div className="py-16 text-center text-sm text-muted-foreground">{children}</div>
}

function Loading() {
  return (
    <div className="space-y-2 pt-2">
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-8 w-full" />
      ))}
    </div>
  )
}

/** Collapsible "已完成" section at the bottom of list and tag pages; fetches only when opened. */
function CompletedSection({ scope }: { scope: TaskScope }) {
  const [open, setOpen] = useState(false)
  const [selectedId, select] = useSelectedTask()
  const { data: done = [], isLoading } = useTasks(scope, "done", open)
  return (
    <div className="mt-4">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1 px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
      >
        <ChevronRightIcon className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        已完成
      </button>
      {open &&
        (isLoading ? (
          <Loading />
        ) : done.length ? (
          <PlainTaskList tasks={done} selectedId={selectedId} onSelect={select} />
        ) : (
          <Empty>还没有完成的任务</Empty>
        ))}
    </div>
  )
}

const VIEW_TITLES: Record<SmartView, string> = {
  inbox: "收集箱",
  today: "今天",
  tomorrow: "明天",
  next7: "最近 7 天",
  completed: "已完成",
  trash: "回收站",
  agent: "Agent",
}

/** Today / tomorrow / next 7 days: grouped by date, not draggable. */
export function DateViewPage({ view }: { view: "today" | "tomorrow" | "next7" }) {
  const scope: TaskScope = { kind: "view", view }
  const { data: tasks = [], isLoading } = useTasks(scope)
  const [selectedId, select] = useSelectedTask()
  const roots = tasks.filter((t) => !t.parent_id || !tasks.some((p) => p.id === t.parent_id))
  return (
    <PageFrame title={VIEW_TITLES[view]} count={roots.length}>
      <QuickAdd scope={scope} placeholder={`添加任务至「${VIEW_TITLES[view]}」，回车保存`} />
      {isLoading ? (
        <Loading />
      ) : tasks.length ? (
        <PlainTaskList tasks={tasks} selectedId={selectedId} onSelect={select} grouping="due" showListName keepOrder />
      ) : (
        <Empty>{view === "today" ? "今天没有任务，享受一下" : "没有任务"}</Empty>
      )}
    </PageFrame>
  )
}

function ViewToggle({ list }: { list: TaskList }) {
  const updateList = useUpdateList()
  return (
    <ToggleGroup
      type="single"
      size="sm"
      value={list.view_mode}
      onValueChange={(value) =>
        value && updateList.mutate({ id: list.id, body: { view_mode: value as TaskList["view_mode"] } })
      }
    >
      <ToggleGroupItem value="list" aria-label="列表视图" title="列表视图">
        <ListIcon />
      </ToggleGroupItem>
      <ToggleGroupItem value="kanban" aria-label="看板视图" title="看板视图">
        <SquareKanbanIcon />
      </ToggleGroupItem>
    </ToggleGroup>
  )
}

function ListBody({ list, title }: { list: TaskList; title: string }) {
  const scope: TaskScope = { kind: "list", listId: list.id }
  const kanban = list.view_mode === "kanban"
  const { data: tasks = [], isLoading } = useTasks(scope)
  const { data: doneTasks = [] } = useTasks(scope, "done", kanban)
  const { data: sections = [] } = useSections(list.id)
  const createSection = useCreateSection(list.id)
  const [selectedId, select] = useSelectedTask()
  const [sectionDialogOpen, setSectionDialogOpen] = useState(false)
  const roots = tasks.filter((t) => !t.parent_id)

  return (
    <PageFrame
      title={title}
      count={roots.length}
      fullBleed={kanban}
      actions={
        <>
          {!kanban && (
            <Button variant="ghost" size="icon-sm" title="添加分组" onClick={() => setSectionDialogOpen(true)}>
              <ListPlusIcon />
            </Button>
          )}
          <ViewToggle list={list} />
        </>
      }
    >
      {kanban ? (
        isLoading ? (
          <div className="px-3 sm:px-6">
            <Loading />
          </div>
        ) : (
          <KanbanBoard
            listId={list.id}
            tasks={tasks}
            doneTasks={doneTasks}
            sections={sections}
            selectedId={selectedId}
            onSelect={select}
          />
        )
      ) : (
        <>
          <QuickAdd scope={scope} placeholder={`添加任务至「${title}」，回车保存`} />
          {isLoading ? (
            <Loading />
          ) : tasks.length || sections.length ? (
            <SortableTaskList tasks={tasks} sections={sections} selectedId={selectedId} onSelect={select} />
          ) : (
            <Empty>没有任务</Empty>
          )}
          <CompletedSection scope={scope} />
        </>
      )}
      <NameDialog
        open={sectionDialogOpen}
        onOpenChange={setSectionDialogOpen}
        title="添加分组"
        placeholder="分组名称"
        onSubmit={(name) => createSection.mutate({ name })}
      />
    </PageFrame>
  )
}

export function InboxPage() {
  const { data: lists } = useLists()
  const inbox = lists?.find((l) => l.is_inbox)
  if (!inbox) return <PageFrame title="收集箱">{lists ? <Empty>找不到收集箱</Empty> : <Loading />}</PageFrame>
  return <ListBody list={inbox} title="收集箱" />
}

export function ListPage() {
  const { listId = "" } = useParams()
  const { data: lists } = useLists()
  const list = lists?.find((l) => l.id === listId)
  if (!list) return <PageFrame title="清单">{lists ? <Empty>找不到这个清单</Empty> : <Loading />}</PageFrame>
  return <ListBody key={list.id} list={list} title={list.is_inbox ? "收集箱" : list.name} />
}

export function TagPage() {
  const { tagId = "" } = useParams()
  const { data: tags } = useTags()
  const tag = tags?.find((t) => t.id === tagId)
  const scope: TaskScope = { kind: "tag", tagId }
  const { data: tasks = [], isLoading } = useTasks(scope)
  const [selectedId, select] = useSelectedTask()
  const title = tag ? `#${tag.name}` : "标签"
  return (
    <PageFrame title={title} count={tasks.filter((t) => !t.parent_id).length}>
      <QuickAdd scope={scope} placeholder={`添加带「${tag?.name ?? ""}」标签的任务，回车保存`} />
      {isLoading ? (
        <Loading />
      ) : tasks.length ? (
        <PlainTaskList tasks={tasks} selectedId={selectedId} onSelect={select} showListName />
      ) : (
        <Empty>没有任务</Empty>
      )}
      <CompletedSection scope={scope} />
    </PageFrame>
  )
}

export function CompletedPage() {
  const { data: tasks = [], isLoading } = useTasks({ kind: "view", view: "completed" })
  const [selectedId, select] = useSelectedTask()
  return (
    <PageFrame title="已完成">
      {isLoading ? (
        <Loading />
      ) : tasks.length ? (
        <PlainTaskList tasks={tasks} selectedId={selectedId} onSelect={select} showListName keepOrder />
      ) : (
        <Empty>还没有完成的任务</Empty>
      )}
    </PageFrame>
  )
}

const AGENT_COLUMNS: { key: string; label: string; hint: string }[] = [
  { key: "triaging", label: "分析中", hint: "Agent 正在分析" },
  { key: "awaiting_decision", label: "待你决策", hint: "看看建议：让它执行，或者自己来" },
  { key: "executing", label: "执行中", hint: "Agent 正在执行" },
  { key: "awaiting_review", label: "待验收", hint: "Agent 做完了，等你验收" },
]

/** Tasks handed to the agent, one column per agent state. Read-only: states move by actions. */
export function AgentPage() {
  const { data: tasks = [], isLoading } = useTasks({ kind: "view", view: "agent" })
  const [selectedId, select] = useSelectedTask()
  const roots = tasks.filter((t) => !t.parent_id)
  const columns = [
    ...AGENT_COLUMNS.map((col) => ({ ...col, optional: false, cards: roots.filter((t) => t.agent_state === col.key) })),
    {
      key: "idle",
      label: "已指派",
      hint: "",
      optional: true,
      cards: roots.filter((t) => !t.agent_state && !t.repeat_rule),
    },
    {
      key: "scheduled",
      label: "定时执行",
      hint: "",
      optional: true,
      cards: roots.filter((t) => !t.agent_state && t.repeat_rule),
    },
  ]

  return (
    <PageFrame title="Agent" fullBleed>
      {isLoading ? (
        <div className="px-3 sm:px-6">
          <Loading />
        </div>
      ) : (
        <div className="flex h-full items-start gap-3 overflow-x-auto px-3 pb-4 max-sm:snap-x max-sm:snap-mandatory sm:px-6">
          {columns.map(({ key, label, hint, optional, cards }) => {
            if (optional && cards.length === 0) return null
            return (
              <div key={key} className="flex max-h-full w-[85vw] shrink-0 snap-center flex-col rounded-xl bg-muted/60 sm:w-72">
                <div className="flex h-10 shrink-0 items-center gap-2 px-3">
                  <span className="text-sm font-medium">{label}</span>
                  <span className="text-xs text-muted-foreground">{cards.length}</span>
                </div>
                <div className="flex min-h-16 flex-col gap-2 overflow-y-auto px-2 pb-2">
                  {cards.length ? (
                    cards.map((t) => <TaskCard key={t.id} task={t} selected={selectedId === t.id} onSelect={() => select(t.id)} />)
                  ) : (
                    <p className="px-1 py-3 text-xs text-muted-foreground">{hint}</p>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </PageFrame>
  )
}

export function TrashPage() {
  const { data: tasks = [], isLoading } = useTasks({ kind: "view", view: "trash" })
  const emptyTrash = useEmptyTrash()
  const [selectedId, select] = useSelectedTask()
  const [confirmOpen, setConfirmOpen] = useState(false)
  return (
    <PageFrame
      title="回收站"
      actions={
        tasks.length > 0 && (
          <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setConfirmOpen(true)}>
            <Trash2Icon />
            清空
          </Button>
        )
      }
    >
      <p className="px-2 pb-2 text-xs text-muted-foreground">回收站里的任务会在 30 天后自动删除。</p>
      {isLoading ? (
        <Loading />
      ) : tasks.length ? (
        <PlainTaskList tasks={tasks} selectedId={selectedId} onSelect={select} showListName keepOrder />
      ) : (
        <Empty>回收站是空的</Empty>
      )}
      <ConfirmDialog
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        title="清空回收站？"
        description="回收站里的任务会被永久删除，无法恢复。"
        confirmLabel="清空"
        onConfirm={() => {
          emptyTrash.mutate()
          select(null)
        }}
      />
    </PageFrame>
  )
}
