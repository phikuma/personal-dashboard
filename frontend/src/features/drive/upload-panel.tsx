import { useEffect, useState } from "react"
import { ChevronDownIcon, PauseIcon, PlayIcon, RotateCwIcon, XIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { useUploads, type UploadItem } from "@/features/drive/uploads"
import { formatSize } from "@/features/drive/format"

const STATUS: Record<UploadItem["status"], string> = {
  queued: "等待中",
  uploading: "上传中",
  paused: "已暂停",
  done: "完成",
  error: "失败",
  cancelled: "已取消",
}

function Row({ item }: { item: UploadItem }) {
  const { pause, resume, cancel } = useUploads()
  const pct = item.file.size ? Math.round((item.loaded / item.file.size) * 100) : 100
  const active = item.status === "uploading" || item.status === "queued"
  return (
    <li className="grid gap-1 px-3 py-2">
      <div className="flex items-center gap-2 text-xs">
        <span className="min-w-0 flex-1 truncate" title={`${item.dir || "我的云盘"}/${item.name}`}>
          {item.entry?.name ?? item.name}
        </span>
        <span className={cn("shrink-0 text-muted-foreground", item.status === "error" && "text-red-500")}>
          {item.status === "uploading" ? `${pct}%` : STATUS[item.status]}
        </span>
        {active && (
          <Button variant="ghost" size="icon-xs" aria-label="暂停" onClick={() => pause(item.key)}>
            <PauseIcon />
          </Button>
        )}
        {(item.status === "paused" || item.status === "error") && (
          <Button variant="ghost" size="icon-xs" aria-label={item.status === "error" ? "重试" : "继续"} onClick={() => resume(item.key)}>
            {item.status === "error" ? <RotateCwIcon /> : <PlayIcon />}
          </Button>
        )}
        {item.status !== "done" && item.status !== "cancelled" && (
          <Button variant="ghost" size="icon-xs" aria-label="取消上传" onClick={() => cancel(item.key)}>
            <XIcon />
          </Button>
        )}
      </div>
      {item.status !== "done" && item.status !== "cancelled" && (
        <div className="h-1 overflow-hidden rounded-full bg-muted">
          <div
            className={cn("h-full rounded-full bg-primary transition-[width]", item.status === "error" && "bg-red-500")}
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
      {item.error && <span className="text-xs text-red-500">{item.error}</span>}
      {item.status === "uploading" && (
        <span className="text-[10px] text-muted-foreground tabular-nums">
          {formatSize(item.loaded)} / {formatSize(item.file.size)}
        </span>
      )}
    </li>
  )
}

/** Floating upload queue in the bottom-right corner; lives in the app layout so uploads keep going. */
export function UploadPanel() {
  const { items, clearFinished } = useUploads()
  const [collapsed, setCollapsed] = useState(false)
  const finished = items.filter((i) => i.status === "done").length
  const busy = items.some((i) => i.status === "uploading" || i.status === "queued")

  // Tidy up a few seconds after everything finished; failed and paused uploads stay.
  useEffect(() => {
    if (busy || !items.length) return
    const id = setTimeout(clearFinished, 4000)
    return () => clearTimeout(id)
  }, [busy, items.length, clearFinished])

  if (!items.length) return null

  return (
    <div className="fixed right-4 bottom-4 z-50 w-80 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border bg-popover shadow-lg">
      <div className="flex h-10 items-center gap-2 border-b px-3">
        <span className="flex-1 text-sm font-medium">
          {busy ? "正在上传" : "上传完成"} {finished}/{items.length}
        </span>
        <Button variant="ghost" size="icon-xs" aria-label={collapsed ? "展开" : "收起"} onClick={() => setCollapsed((c) => !c)}>
          <ChevronDownIcon className={cn("transition-transform", collapsed && "rotate-180")} />
        </Button>
        {!busy && (
          <Button variant="ghost" size="icon-xs" aria-label="关闭" onClick={clearFinished}>
            <XIcon />
          </Button>
        )}
      </div>
      {!collapsed && (
        <ul className="max-h-72 divide-y overflow-y-auto">
          {items.map((item) => (
            <Row key={item.key} item={item} />
          ))}
        </ul>
      )}
    </div>
  )
}
