import { useState } from "react"
import { formatDistanceToNow } from "date-fns"
import { zhCN } from "date-fns/locale"
import { toast } from "sonner"
import { RotateCcwIcon, Trash2Icon } from "lucide-react"

import { ConfirmDialog } from "@/components/confirm-dialog"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { parentOf, useDriveMutations, useTrash, type TrashItem } from "@/features/drive/api"
import { FileIcon } from "@/features/drive/file-icon"
import { formatSize } from "@/features/drive/format"

/** Deleted drive items: restore to where they were, or delete for good. Purged after 30 days. */
export function TrashView() {
  const { data: items = [], isLoading } = useTrash()
  const m = useDriveMutations()
  const [confirm, setConfirm] = useState<TrashItem | "all" | null>(null)
  const onError = (err: Error) => toast.error(err.message)

  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-10 shrink-0 items-center gap-2 px-3 sm:px-6">
        <span className="text-xs text-muted-foreground">删除的文件保留 30 天</span>
        {items.length > 0 && (
          <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setConfirm("all")}>
            清空回收站
          </Button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-24 sm:px-6">
        {isLoading ? (
          <Skeleton className="h-9 w-full" />
        ) : items.length ? (
          <ul className="border-t">
            {items.map((item) => {
              return (
                <li key={item.id} className="flex h-12 items-center gap-2 border-b px-2 text-sm">
                  <FileIcon name={item.name} isDir={item.is_dir} className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate">{item.name}</div>
                    <div className="truncate text-xs text-muted-foreground">
                      {parentOf(item.path) || "我的云盘"} · {formatDistanceToNow(new Date(item.deleted_at), { locale: zhCN, addSuffix: true })}删除
                    </div>
                  </div>
                  <span className="w-20 shrink-0 text-right text-xs text-muted-foreground tabular-nums max-sm:hidden">
                    {formatSize(item.size)}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`恢复 ${item.name}`}
                    onClick={() =>
                      m.restore.mutate(item.id, {
                        onSuccess: (entry) => toast.success(`已恢复到「${entry.path}」`),
                        onError,
                      })
                    }
                  >
                    <RotateCcwIcon />
                  </Button>
                  <Button variant="ghost" size="icon-sm" aria-label={`彻底删除 ${item.name}`} onClick={() => setConfirm(item)}>
                    <Trash2Icon />
                  </Button>
                </li>
              )
            })}
          </ul>
        ) : (
          <div className="py-16 text-center text-sm text-muted-foreground">回收站是空的</div>
        )}
      </div>
      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={confirm === "all" ? "清空回收站？" : `彻底删除「${confirm?.name}」？`}
        description="删除后无法恢复。"
        confirmLabel="彻底删除"
        onConfirm={() =>
          confirm === "all" ? m.emptyTrash.mutate(undefined, { onError }) : confirm && m.purge.mutate(confirm.id, { onError })
        }
      />
    </div>
  )
}
