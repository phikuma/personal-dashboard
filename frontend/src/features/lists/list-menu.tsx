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
import { ListDialog } from "@/features/lists/list-dialog"
import { useDeleteList } from "@/features/lists/api"
import type { TaskList } from "@/lib/api/types"

export function ListMenu({ list }: { list: TaskList }) {
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const deleteList = useDeleteList()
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
      <ListDialog open={editOpen} onOpenChange={setEditOpen} list={list} />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title={`删除清单「${list.name}」？`}
        description="清单里的任务会移到回收站。"
        onConfirm={() => {
          deleteList.mutate(list.id)
          if (pathname === `/lists/${list.id}`) navigate("/inbox")
        }}
      />
    </>
  )
}
