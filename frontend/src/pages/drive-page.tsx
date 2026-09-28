import { useEffect, useRef, useState, type ReactNode } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { format, isThisYear } from "date-fns"
import { toast } from "sonner"
import {
  ChevronRightIcon,
  DownloadIcon,
  FolderInputIcon,
  FolderPlusIcon,
  FolderUpIcon,
  HardDriveDownloadIcon,
  MoreHorizontalIcon,
  PencilIcon,
  SearchIcon,
  Trash2Icon,
  UploadIcon,
  XIcon,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { NameDialog } from "@/components/name-dialog"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  IMPORT_DIR,
  driveUrl,
  joinPath,
  parentOf,
  rawUrl,
  useDriveList,
  useDriveMutations,
  useDriveSearch,
  type DriveEntry,
  type DriveRoot,
} from "@/features/drive/api"
import { DrivePicker } from "@/features/drive/drive-picker"
import { FilePreview, type PreviewFile } from "@/features/drive/file-preview"
import { FileIcon } from "@/features/drive/file-icon"
import { formatSize } from "@/features/drive/format"
import { TrashView } from "@/features/drive/trash-view"
import { droppedFiles, pickedFolderFiles, uploadTree, useUploads } from "@/features/drive/uploads"
import { PageFrame } from "@/pages/task-page"

const ROOTS: { key: DriveRoot | "trash"; label: string }[] = [
  { key: "drive", label: "我的云盘" },
  { key: "agent", label: "Agent" },
  { key: "trash", label: "回收站" },
]

function formatTime(iso: string) {
  const d = new Date(iso)
  return format(d, isThisYear(d) ? "M月d日 HH:mm" : "yyyy年M月d日")
}

const toPreview = (e: DriveEntry): PreviewFile => ({ root: e.root, path: e.path, name: e.name, mime: e.mime, size: e.size })

function RootTabs({ current }: { current: DriveRoot | "trash" }) {
  return (
    <div className="flex gap-1 rounded-lg bg-muted p-0.5">
      {ROOTS.map((r) => (
        <Link
          key={r.key}
          to={driveUrl(r.key)}
          className={cn(
            "rounded-md px-2.5 py-1 text-xs",
            r.key === current ? "bg-background font-medium shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {r.label}
        </Link>
      ))}
    </div>
  )
}

function Breadcrumbs({ root, path }: { root: DriveRoot; path: string }) {
  const parts = path ? path.split("/") : []
  return (
    <nav className="flex min-w-0 flex-wrap items-center gap-0.5 text-sm">
      <Link to={driveUrl(root)} className="rounded px-1 hover:bg-accent">
        {root === "drive" ? "我的云盘" : "Agent"}
      </Link>
      {parts.map((name, i) => (
        <span key={i} className="flex min-w-0 items-center gap-0.5">
          <ChevronRightIcon className="size-3.5 shrink-0 text-muted-foreground" />
          {i === parts.length - 1 ? (
            <span className="truncate px-1 font-medium">{name}</span>
          ) : (
            <Link to={driveUrl(root, parts.slice(0, i + 1).join("/"))} className="truncate rounded px-1 hover:bg-accent">
              {name}
            </Link>
          )}
        </span>
      ))}
    </nav>
  )
}

type RowActions = {
  onOpen: (entry: DriveEntry) => void
  onRename: (entry: DriveEntry) => void
  onMove: (paths: string[]) => void
  onDelete: (paths: string[]) => void
  onImport: (paths: string[]) => void
}

function EntryRow({
  entry,
  selected,
  onToggle,
  actions,
  showParent,
}: {
  entry: DriveEntry
  selected: boolean
  onToggle: () => void
  actions: RowActions
  showParent?: boolean
}) {
  const writable = entry.root === "drive"
  return (
    <li className={cn("group flex h-11 items-center gap-2 border-b px-2 text-sm hover:bg-accent/50", selected && "bg-accent/60")}>
      <Checkbox checked={selected} onCheckedChange={onToggle} aria-label={`选择 ${entry.name}`} />
      <button type="button" onClick={() => actions.onOpen(entry)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
        <FileIcon name={entry.name} isDir={entry.is_dir} mime={entry.mime} className={cn("size-4 shrink-0", entry.is_dir ? "text-sky-500" : "text-muted-foreground")} />
        <span className="min-w-0 truncate">{entry.name}</span>
        {showParent && parentOf(entry.path) && (
          <span className="min-w-0 truncate text-xs text-muted-foreground">{parentOf(entry.path)}</span>
        )}
      </button>
      <span className="w-20 shrink-0 text-right text-xs text-muted-foreground tabular-nums max-sm:hidden">
        {entry.is_dir ? "" : formatSize(entry.size)}
      </span>
      <span className="w-32 shrink-0 text-right text-xs text-muted-foreground tabular-nums max-md:hidden">
        {formatTime(entry.mtime)}
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label="更多操作" className="sm:opacity-0 sm:group-hover:opacity-100 data-[state=open]:opacity-100">
            <MoreHorizontalIcon />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {!entry.is_dir && (
            <DropdownMenuItem asChild>
              <a href={rawUrl(entry.root, entry.path, true)}>
                <DownloadIcon />
                下载
              </a>
            </DropdownMenuItem>
          )}
          {writable ? (
            <>
              <DropdownMenuItem onSelect={() => actions.onRename(entry)}>
                <PencilIcon />
                重命名
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => actions.onMove([entry.path])}>
                <FolderInputIcon />
                移动到…
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" onSelect={() => actions.onDelete([entry.path])}>
                <Trash2Icon />
                删除
              </DropdownMenuItem>
            </>
          ) : (
            <DropdownMenuItem onSelect={() => actions.onImport([entry.path])}>
              <HardDriveDownloadIcon />
              收进云盘
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return <div className="py-16 text-center text-sm text-muted-foreground">{children}</div>
}

export function DrivePage() {
  const params = useParams()
  const root = (params.root ?? "drive") as DriveRoot | "trash"
  if (root === "trash") {
    return (
      <PageFrame title="云盘" actions={<RootTabs current="trash" />} fullBleed>
        <TrashView />
      </PageFrame>
    )
  }
  return <Browser key={root} root={root} path={params["*"] ?? ""} />
}

function Browser({ root, path }: { root: DriveRoot; path: string }) {
  const navigate = useNavigate()
  const writable = root === "drive"
  const [query, setQuery] = useState("")
  const searching = writable && query.trim().length > 0
  const { data, isLoading, error } = useDriveList(root, path)
  const search = useDriveSearch(searching ? query.trim() : "")
  const entries = searching ? (search.data ?? []) : (data?.entries ?? [])
  const m = useDriveMutations()

  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [preview, setPreview] = useState<number | null>(null)
  const [renaming, setRenaming] = useState<DriveEntry | null>(null)
  const [creating, setCreating] = useState(false)
  const [moving, setMoving] = useState<string[] | null>(null)
  const [dragOver, setDragOver] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const folderInput = useRef<HTMLInputElement>(null)

  useEffect(() => setSelected(new Set()), [path, query])

  const files = entries.filter((e) => !e.is_dir)
  const onError = (err: Error) => toast.error(err.message)
  const actions: RowActions = {
    onOpen: (entry) => {
      if (entry.is_dir) {
        setQuery("")
        navigate(driveUrl(root, entry.path))
      } else setPreview(files.indexOf(entry))
    },
    onRename: setRenaming,
    onMove: setMoving,
    onDelete: (paths) =>
      m.remove.mutate(paths, {
        onSuccess: () => {
          setSelected(new Set())
          toast.success(`已移到回收站（${paths.length} 项）`, {
            action: { label: "查看", onClick: () => navigate(driveUrl("trash")) },
          })
        },
        onError,
      }),
    onImport: async (paths) => {
      try {
        for (const p of paths) await m.importFromAgent.mutateAsync({ path: p, to: IMPORT_DIR })
        setSelected(new Set())
        toast.success(`已收进云盘「${IMPORT_DIR}」`, {
          action: { label: "查看", onClick: () => navigate(driveUrl("drive", IMPORT_DIR)) },
        })
      } catch (err) {
        onError(err as Error)
      }
    },
  }

  const upload = (list: FileList | null) => {
    if (list?.length) useUploads.getState().add([...list].map((file) => ({ file, dir: path })))
  }

  const toggle = (p: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(p)) next.delete(p)
      else next.add(p)
      return next
    })

  const headerActions = (
    <>
      <RootTabs current={root} />
      {writable && (
        <>
          <div className="relative ml-1 max-sm:hidden">
            <SearchIcon className="absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索文件名"
              className="h-8 w-44 pl-7 text-sm"
            />
          </div>
          <Button variant="ghost" size="icon-sm" aria-label="新建文件夹" onClick={() => setCreating(true)}>
            <FolderPlusIcon />
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm">
                <UploadIcon />
                <span className="max-sm:hidden">上传</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => fileInput.current?.click()}>
                <UploadIcon />
                上传文件
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => folderInput.current?.click()}>
                <FolderUpIcon />
                上传文件夹
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <input
            ref={fileInput}
            type="file"
            multiple
            hidden
            onChange={(e) => {
              upload(e.target.files)
              e.target.value = ""
            }}
          />
          <input
            ref={folderInput}
            type="file"
            hidden
            {...{ webkitdirectory: "" }}
            onChange={(e) => {
              const tree = e.target.files?.length ? pickedFolderFiles(e.target.files) : []
              e.target.value = ""
              if (tree.length) void uploadTree(path, tree).catch(onError)
            }}
          />
        </>
      )}
    </>
  )

  const selection = [...selected]
  return (
    <PageFrame title="云盘" actions={headerActions} fullBleed>
      <div
        className="relative flex h-full flex-col"
        onDragOver={(e) => {
          if (!writable || !e.dataTransfer.types.includes("Files")) return
          e.preventDefault()
          setDragOver(true)
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragOver(false)
        }}
        onDrop={(e) => {
          if (!writable) return
          e.preventDefault()
          setDragOver(false)
          void droppedFiles(e.dataTransfer)
            .then((tree) => uploadTree(path, tree))
            .catch(onError)
        }}
      >
        <div className="flex min-h-10 shrink-0 items-center gap-2 px-3 sm:px-6">
          {selection.length ? (
            <>
              <span className="text-sm">已选 {selection.length} 项</span>
              <div className="ml-auto flex gap-1">
                {writable ? (
                  <>
                    <Button variant="outline" size="sm" onClick={() => setMoving(selection)}>
                      <FolderInputIcon />
                      移动到…
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => actions.onDelete(selection)}>
                      <Trash2Icon />
                      删除
                    </Button>
                  </>
                ) : (
                  <Button variant="outline" size="sm" onClick={() => actions.onImport(selection)}>
                    <HardDriveDownloadIcon />
                    收进云盘
                  </Button>
                )}
                <Button variant="ghost" size="icon-sm" aria-label="取消选择" onClick={() => setSelected(new Set())}>
                  <XIcon />
                </Button>
              </div>
            </>
          ) : searching ? (
            <span className="text-sm text-muted-foreground">「{query.trim()}」的搜索结果</span>
          ) : (
            <Breadcrumbs root={root} path={path} />
          )}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-24 sm:px-6">
          {writable && (
            <div className="relative mb-2 sm:hidden">
              <SearchIcon className="absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索文件名" className="h-8 pl-7 text-sm" />
            </div>
          )}
          {isLoading && !searching ? (
            <div className="grid gap-2 pt-2">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-9 w-full" />
              ))}
            </div>
          ) : error && !searching ? (
            <Empty>
              {error.message}
              <div className="mt-3">
                <Button variant="outline" size="sm" onClick={() => navigate(driveUrl(root))}>
                  回到根目录
                </Button>
              </div>
            </Empty>
          ) : entries.length ? (
            <ul className="border-t">
              {entries.map((entry) => (
                <EntryRow
                  key={entry.path}
                  entry={entry}
                  selected={selected.has(entry.path)}
                  onToggle={() => toggle(entry.path)}
                  actions={actions}
                  showParent={searching}
                />
              ))}
            </ul>
          ) : searching ? (
            <Empty>没有找到</Empty>
          ) : writable ? (
            <Empty>这个文件夹是空的。把文件拖进来，或者点右上角上传。</Empty>
          ) : (
            <Empty>{path ? "这个文件夹是空的" : "Agent 还没有产出文件"}</Empty>
          )}
        </div>

        {dragOver && (
          <div className="pointer-events-none absolute inset-2 flex items-center justify-center rounded-xl border-2 border-dashed border-primary bg-primary/5 text-sm font-medium text-primary">
            松开上传到「{path ? path.split("/").pop() : "我的云盘"}」
          </div>
        )}
      </div>

      <FilePreview files={files.map(toPreview)} index={preview} onIndexChange={setPreview} />
      <NameDialog
        open={creating}
        onOpenChange={setCreating}
        title="新建文件夹"
        placeholder="文件夹名称"
        onSubmit={(name) => m.mkdir.mutate(joinPath(path, name), { onError })}
      />
      <NameDialog
        open={!!renaming}
        onOpenChange={(open) => !open && setRenaming(null)}
        title="重命名"
        initialName={renaming?.name}
        onSubmit={(name) => renaming && m.rename.mutate({ path: renaming.path, name }, { onError })}
      />
      <DrivePicker
        open={!!moving}
        onOpenChange={(open) => !open && setMoving(null)}
        title={`移动 ${moving?.length ?? 0} 项到…`}
        mode="folder"
        confirmLabel="移到这里"
        excluded={moving ?? []}
        onPick={({ folder }) =>
          moving &&
          m.move.mutate(
            { paths: moving, to: folder },
            { onSuccess: () => setSelected(new Set()), onError },
          )
        }
      />
    </PageFrame>
  )
}
