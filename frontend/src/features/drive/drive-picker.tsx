import { useState } from "react"
import { CheckIcon, ChevronRightIcon, HardDriveIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { useDriveList, type DriveEntry } from "@/features/drive/api"
import { FileIcon } from "@/features/drive/file-icon"

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  /** "folder": pick the folder being viewed; "files": tick files. */
  mode: "folder" | "files"
  confirmLabel: string
  /** Folders that can't be the destination (e.g. the ones being moved). */
  excluded?: string[]
  onPick: (result: { folder: string; files: DriveEntry[] }) => void
}

export function DrivePicker({ open, onOpenChange, title, mode, confirmLabel, excluded = [], onPick }: Props) {
  const [path, setPath] = useState("")
  const [picked, setPicked] = useState<Map<string, DriveEntry>>(() => new Map())
  const { data, isLoading } = useDriveList("drive", path)
  const entries = (data?.entries ?? []).filter((e) => mode === "files" || e.is_dir)
  const blocked = excluded.some((x) => path === x || path.startsWith(`${x}/`))
  const crumbs = path ? path.split("/") : []

  const close = (next: boolean) => {
    onOpenChange(next)
    if (!next) {
      setPath("")
      setPicked(new Map())
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="flex max-h-[80vh] flex-col sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <nav className="flex flex-wrap items-center gap-0.5 text-sm">
          <button type="button" onClick={() => setPath("")} className="flex items-center gap-1 rounded px-1 hover:bg-accent">
            <HardDriveIcon className="size-3.5" />
            我的云盘
          </button>
          {crumbs.map((name, i) => (
            <span key={i} className="flex items-center gap-0.5">
              <ChevronRightIcon className="size-3.5 text-muted-foreground" />
              <button
                type="button"
                onClick={() => setPath(crumbs.slice(0, i + 1).join("/"))}
                className="rounded px-1 hover:bg-accent"
              >
                {name}
              </button>
            </span>
          ))}
        </nav>
        <ul className="-mx-2 min-h-40 flex-1 overflow-y-auto">
          {isLoading ? (
            <Skeleton className="mx-2 h-8" />
          ) : entries.length ? (
            entries.map((entry) => {
              const checked = picked.has(entry.path)
              return (
                <li key={entry.path}>
                  <button
                    type="button"
                    aria-pressed={mode === "files" && !entry.is_dir ? checked : undefined}
                    onClick={() => {
                      if (entry.is_dir) setPath(entry.path)
                      else
                        setPicked((prev) => {
                          const next = new Map(prev)
                          if (checked) next.delete(entry.path)
                          else next.set(entry.path, entry)
                          return next
                        })
                    }}
                    className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent")}
                  >
                    {mode === "files" && !entry.is_dir && (
                      // A plain box, not <Checkbox>: that renders a button, and this row already is one.
                      <span
                        aria-hidden
                        className={cn(
                          "flex size-4 shrink-0 items-center justify-center rounded-[4px] border",
                          checked ? "border-primary bg-primary text-primary-foreground" : "border-input",
                        )}
                      >
                        {checked && <CheckIcon className="size-3" />}
                      </span>
                    )}
                    <FileIcon name={entry.name} isDir={entry.is_dir} mime={entry.mime} className={cn("size-4 shrink-0", entry.is_dir ? "text-sky-500" : "text-muted-foreground")} />
                    <span className="min-w-0 flex-1 truncate">{entry.name}</span>
                    {entry.is_dir && <ChevronRightIcon className="size-4 text-muted-foreground" />}
                  </button>
                </li>
              )
            })
          ) : (
            <li className="px-2 py-6 text-center text-sm text-muted-foreground">
              {mode === "folder" ? "没有子文件夹" : "空文件夹"}
            </li>
          )}
        </ul>
        <DialogFooter>
          <Button variant="ghost" onClick={() => close(false)}>
            取消
          </Button>
          <Button
            disabled={mode === "folder" ? blocked : picked.size === 0}
            onClick={() => {
              onPick({ folder: path, files: [...picked.values()] })
              close(false)
            }}
          >
            {mode === "files" && picked.size ? `${confirmLabel}（${picked.size}）` : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
