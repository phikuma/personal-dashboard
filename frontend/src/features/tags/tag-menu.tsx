import { useState } from "react"
import { useLocation, useNavigate } from "react-router"
import { MoreHorizontalIcon, PencilIcon, Trash2Icon } from "lucide-react"

import { ConfirmDialog } from "@/components/confirm-dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { SidebarMenuAction } from "@/components/ui/sidebar"
import { TagDialog } from "@/features/tags/tag-dialog"
import { useDeleteTag } from "@/features/tags/api"
import type { Tag } from "@/lib/api/types"

export function TagMenu({ tag }: { tag: Tag }) {
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const deleteTag = useDeleteTag()
  const navigate = useNavigate()
  const { pathname } = useLocation()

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
          <DropdownMenuItem onSelect={() => setEditOpen(true)}>
            <PencilIcon />
            编辑
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onSelect={() => setDeleteOpen(true)}>
            <Trash2Icon />
            删除
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <TagDialog open={editOpen} onOpenChange={setEditOpen} tag={tag} />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title={`删除标签「${tag.name}」？`}
        description="任务不会被删除，只是去掉这个标签。"
        onConfirm={() => {
          deleteTag.mutate(tag.id)
          if (pathname === `/tags/${tag.id}`) navigate("/today")
        }}
      />
    </>
  )
}
