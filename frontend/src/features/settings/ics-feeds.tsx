import { useState, type ReactNode } from "react"
import { formatDistanceToNow } from "date-fns"
import { zhCN } from "date-fns/locale"
import { toast } from "sonner"
import { CalendarPlusIcon, CopyIcon, MoreHorizontalIcon, PlusIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { useLists } from "@/features/lists/api"
import {
  useDeleteIcsFeed,
  useIcsFeeds,
  useRotateIcsFeed,
  useSaveIcsFeed,
  type IcsFeed,
  type IcsFilters,
} from "@/features/settings/api"
import { useTags } from "@/features/tags/api"

const ASSIGNEES = { any: "不限", me: "我", agent: "Agent" } as const

function useFilterSummary() {
  const { data: lists = [] } = useLists()
  const { data: tags = [] } = useTags()
  return (f: IcsFilters) => {
    const listNames = (f.list_ids ?? []).map((id) => {
      const l = lists.find((x) => x.id === id)
      return l ? (l.is_inbox ? "收集箱" : l.name) : "已删除的清单"
    })
    const tagNames = (f.tag_ids ?? []).map((id) => `#${tags.find((t) => t.id === id)?.name ?? "?"}`)
    return [
      listNames.length ? listNames.join("、") : "全部清单",
      ...tagNames,
      f.assignee ? `负责人：${ASSIGNEES[f.assignee]}` : null,
      f.include_done ? "含已完成" : null,
    ]
      .filter(Boolean)
      .join(" · ")
  }
}

function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn("rounded-md border px-2 py-0.5 text-xs", on ? "border-primary bg-primary/10 text-primary" : "hover:bg-accent")}
    >
      {children}
    </button>
  )
}

function FeedDialog({ feed, open, onOpenChange }: { feed?: IcsFeed; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { data: lists = [] } = useLists()
  const { data: tags = [] } = useTags()
  const save = useSaveIcsFeed()
  const [name, setName] = useState(feed?.name ?? "待办")
  const [filters, setFilters] = useState<IcsFilters>(
    feed?.filters ?? { list_ids: [], tag_ids: [], assignee: null, include_done: false },
  )
  const toggle = (key: "list_ids" | "tag_ids", id: string) =>
    setFilters((f) => {
      const ids = f[key] ?? []
      return { ...f, [key]: ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id] }
    })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{feed ? "编辑日历订阅" : "新建日历订阅"}</DialogTitle>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor="feed-name">名称（日历应用里显示的名字）</Label>
            <Input id="feed-name" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label>清单（不选表示全部）</Label>
            <div className="flex flex-wrap gap-1.5">
              {lists.map((l) => (
                <Toggle key={l.id} on={!!filters.list_ids?.includes(l.id)} onClick={() => toggle("list_ids", l.id)}>
                  {l.is_inbox ? "收集箱" : l.name}
                </Toggle>
              ))}
            </div>
          </div>
          {tags.length > 0 && (
            <div className="grid gap-1.5">
              <Label>标签（带任一标签即可，不选表示不限）</Label>
              <div className="flex flex-wrap gap-1.5">
                {tags.map((t) => (
                  <Toggle key={t.id} on={!!filters.tag_ids?.includes(t.id)} onClick={() => toggle("tag_ids", t.id)}>
                    #{t.name}
                  </Toggle>
                ))}
              </div>
            </div>
          )}
          <div className="flex items-center justify-between gap-3">
            <Label>负责人</Label>
            <Select
              value={filters.assignee ?? "any"}
              onValueChange={(v) => setFilters((f) => ({ ...f, assignee: v === "any" ? null : (v as "me" | "agent") }))}
            >
              <SelectTrigger size="sm" className="w-28">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(ASSIGNEES).map(([value, label]) => (
                  <SelectItem key={value} value={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <label className="flex items-center justify-between gap-3 text-sm">
            包含已完成的任务（标题前加 ✓）
            <Switch checked={!!filters.include_done} onCheckedChange={(v) => setFilters((f) => ({ ...f, include_done: v }))} />
          </label>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            disabled={!name.trim() || save.isPending}
            onClick={() =>
              save.mutate(
                { id: feed?.id, name: name.trim(), filters },
                { onSuccess: () => onOpenChange(false), onError: (err) => toast.error(err.message) },
              )
            }
          >
            保存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function FeedRow({ feed }: { feed: IcsFeed }) {
  const summary = useFilterSummary()
  const rotate = useRotateIcsFeed()
  const remove = useDeleteIcsFeed()
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<"rotate" | "delete" | null>(null)

  return (
    <div className="grid gap-2 rounded-lg border p-3">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{feed.name}</div>
          <div className="truncate text-xs text-muted-foreground">{summary(feed.filters)}</div>
          <div className="text-xs text-muted-foreground">
            {feed.last_accessed_at
              ? `最近被拉取：${formatDistanceToNow(new Date(feed.last_accessed_at), { locale: zhCN, addSuffix: true })}`
              : "还没有被拉取过"}
          </div>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label="更多">
              <MoreHorizontalIcon />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => setEditing(true)}>编辑</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setConfirm("rotate")}>重新生成链接</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onSelect={() => setConfirm("delete")}>
              删除
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={() => navigator.clipboard.writeText(feed.url).then(() => toast.success("链接已复制"))}
        >
          <CopyIcon />
          复制链接
        </Button>
        <Button variant="outline" size="sm" asChild>
          <a href={feed.webcal_url}>
            <CalendarPlusIcon />
            在日历中订阅
          </a>
        </Button>
      </div>
      {editing && <FeedDialog feed={feed} open onOpenChange={setEditing} />}
      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={confirm === "rotate" ? "重新生成链接？" : `删除「${feed.name}」？`}
        description={
          confirm === "rotate"
            ? "旧链接会立即失效，已经订阅的日历需要用新链接重新订阅。"
            : "已经订阅的日历将无法再更新。"
        }
        confirmLabel={confirm === "rotate" ? "重新生成" : "删除"}
        onConfirm={() =>
          confirm === "rotate"
            ? rotate.mutate(feed.id, { onSuccess: () => toast.success("已生成新链接") })
            : remove.mutate(feed.id)
        }
      />
    </div>
  )
}

/** Settings section: ICS feeds that publish dated tasks to calendar apps. */
export function IcsFeeds() {
  const { data: feeds = [] } = useIcsFeeds()
  const [creating, setCreating] = useState(false)
  return (
    <section className="grid gap-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">日历订阅</h2>
        <Button variant="ghost" size="sm" onClick={() => setCreating(true)}>
          <PlusIcon />
          新建
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        把有日期的任务发布成 ICS 链接，iPhone 日历、Google 日历等可以订阅。只读、单向同步；Google 日历大约半天到一天刷新一次。
      </p>
      {feeds.map((feed) => (
        <FeedRow key={feed.id} feed={feed} />
      ))}
      {creating && <FeedDialog open onOpenChange={setCreating} />}
    </section>
  )
}
