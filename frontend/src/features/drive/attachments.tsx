import { useRef, useState } from "react"
import { toast } from "sonner"
import { HardDriveIcon, PaperclipIcon, UploadIcon, XIcon } from "lucide-react"

import { ApiError, api, unwrap } from "@/lib/api/client"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ATTACHMENT_DIR, useAttachmentMutations, useAttachments, type DriveEntry } from "@/features/drive/api"
import { DrivePicker } from "@/features/drive/drive-picker"
import { FilePreview } from "@/features/drive/file-preview"
import { FileIcon } from "@/features/drive/file-icon"
import { formatSize } from "@/features/drive/format"
import { useUploads } from "@/features/drive/uploads"
import type { Task } from "@/lib/api/types"

async function ensureAttachmentDir() {
  try {
    await unwrap(api.POST("/api/v1/drive/folders", { body: { path: ATTACHMENT_DIR } }))
  } catch (err) {
    if (!(err instanceof ApiError && err.status === 409)) throw err
  }
}

/** Task attachments: drive files linked to the task; the agent gets their paths in its prompt. */
export function Attachments({ task, disabled }: { task: Task; disabled?: boolean }) {
  const { data: files = [] } = useAttachments(task.id, task.attachment_count > 0)
  const { attach, detach } = useAttachmentMutations(task.id)
  const [picking, setPicking] = useState(false)
  const [preview, setPreview] = useState<number | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const onError = (err: Error) => toast.error(err.message)

  const upload = async (picked: File[]) => {
    try {
      await ensureAttachmentDir()
      useUploads.getState().add(
        picked.map((file) => ({
          file,
          dir: ATTACHMENT_DIR,
          onDone: (entry: DriveEntry) => entry.id && attach.mutate(entry.id, { onError }),
        })),
      )
    } catch (err) {
      onError(err as Error)
    }
  }

  const shown = task.attachment_count > 0 ? files : []
  const previewable = shown.filter((f) => !f.is_dir)

  return (
    <section className="grid grid-cols-1 gap-1">
      {shown.map((file) => {
        return (
          <div key={file.id} className="group flex h-8 items-center gap-2 rounded-md px-1 text-sm hover:bg-accent/60">
            <FileIcon name={file.name} isDir={file.is_dir} mime={file.mime} className="size-4 shrink-0 text-muted-foreground" />
            <button
              type="button"
              className="min-w-0 flex-1 truncate text-left"
              title={file.path}
              onClick={() => !file.is_dir && setPreview(previewable.indexOf(file))}
            >
              {file.name}
            </button>
            <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{formatSize(file.size)}</span>
            {!disabled && (
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`移除附件 ${file.name}`}
                className="opacity-0 group-hover:opacity-100 max-sm:opacity-100"
                onClick={() => detach.mutate(file.id!, { onError })}
              >
                <XIcon />
              </Button>
            )}
          </div>
        )
      })}
      {!disabled && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="flex h-8 items-center gap-2 rounded-md px-1 text-sm text-muted-foreground hover:bg-accent/60 hover:text-foreground"
            >
              <PaperclipIcon className="size-4" />
              添加附件
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onSelect={() => setPicking(true)}>
              <HardDriveIcon />
              从云盘选择…
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => input.current?.click()}>
              <UploadIcon />
              上传文件
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <input
        ref={input}
        type="file"
        multiple
        hidden
        onChange={(e) => {
          // Copy the files out first: clearing the input empties its FileList.
          const picked = [...(e.target.files ?? [])]
          e.target.value = ""
          if (picked.length) void upload(picked)
        }}
      />
      <DrivePicker
        open={picking}
        onOpenChange={setPicking}
        title="从云盘选择附件"
        mode="files"
        confirmLabel="添加"
        onPick={async ({ files: picked }) => {
          try {
            for (const f of picked) if (f.id) await attach.mutateAsync(f.id)
          } catch (err) {
            onError(err as Error)
          }
        }}
      />
      <FilePreview
        files={previewable.map((f) => ({ root: f.root, path: f.path, name: f.name, mime: f.mime, size: f.size }))}
        index={preview}
        onIndexChange={setPreview}
      />
    </section>
  )
}
