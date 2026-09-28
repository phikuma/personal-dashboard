import { useState } from "react"
import { MoreHorizontalIcon, PencilIcon, Trash2Icon } from "lucide-react"

import { ConfirmDialog } from "@/components/confirm-dialog"
import { NameDialog } from "@/components/name-dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { SidebarMenuAction } from "@/components/ui/sidebar"
import { useDeleteFolder, useUpdateFolder } from "@/features/lists/api"
import type { Folder } from "@/lib/api/types"

export function FolderMenu({ folder }: { folder: Folder }) {
  const [renameOpen, setRenameOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const updateFolder = useUpdateFolder()
  const deleteFolder = useDeleteFolder()

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <SidebarMenuAction showOnHover>
            <MoreHorizontalIcon />
            <span className="sr-only">更多</span>
          </SidebarMenuAction>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="right" align="start">
          <DropdownMenuItem onSelect={() => setRenameOpen(true)}>
            <PencilIcon />
            重命名
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onSelect={() => setDeleteOpen(true)}>
            <Trash2Icon />
            删除文件夹
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <NameDialog
        open={renameOpen}
        onOpenChange={setRenameOpen}
        title="重命名文件夹"
        initialName={folder.name}
        onSubmit={(name) => updateFolder.mutate({ id: folder.id, body: { name } })}
      />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title={`删除文件夹「${folder.name}」？`}
        description="文件夹里的清单不会被删除，会移出文件夹。"
        onConfirm={() => deleteFolder.mutate(folder.id)}
      />
    </>
  )
}
