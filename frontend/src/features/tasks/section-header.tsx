import { useState } from "react"
import { ChevronRightIcon, MoreHorizontalIcon, PencilIcon, Trash2Icon } from "lucide-react"

import { cn } from "@/lib/utils"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { NameDialog } from "@/components/name-dialog"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useDeleteSection, useUpdateSection } from "@/features/lists/api"
import type { Section } from "@/lib/api/types"

/** "···" menu with rename / delete for a section (list group or kanban column). */
export function SectionMenu({ section, className }: { section: Section; className?: string }) {
  const [renameOpen, setRenameOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const updateSection = useUpdateSection()
  const deleteSection = useDeleteSection()

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label="分组操作" className={className}>
            <MoreHorizontalIcon />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => setRenameOpen(true)}>
            <PencilIcon />
            重命名
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onSelect={() => setDeleteOpen(true)}>
            <Trash2Icon />
            删除分组
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <NameDialog
        open={renameOpen}
        onOpenChange={setRenameOpen}
        title="重命名分组"
        initialName={section.name}
        onSubmit={(name) => updateSection.mutate({ id: section.id, body: { name } })}
      />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title={`删除分组「${section.name}」？`}
        description="分组里的任务不会被删除，会移到「未分组」。"
        onConfirm={() => deleteSection.mutate(section.id)}
      />
    </>
  )
}

type Props = {
  /** Undefined means the implicit "未分组" group. */
  section?: Section
  count: number
  collapsed: boolean
  onToggle: () => void
}

export function SectionHeader({ section, count, collapsed, onToggle }: Props) {
  return (
    <div className="group/section flex h-9 items-center gap-1 pt-3 pr-1 pl-2">
      <button
        type="button"
        onClick={onToggle}
        className="flex min-w-0 items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
      >
        <ChevronRightIcon className={cn("size-3.5 transition-transform", !collapsed && "rotate-90")} />
        <span className="truncate">{section?.name ?? "未分组"}</span>
        <span className="font-normal">{count}</span>
      </button>
      {section && (
        <SectionMenu
          section={section}
          className="ml-auto opacity-0 group-hover/section:opacity-100 data-[state=open]:opacity-100 max-md:opacity-100"
        />
      )}
    </div>
  )
}
