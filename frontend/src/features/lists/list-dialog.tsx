import { useEffect, useState } from "react"
import { useNavigate } from "react-router"

import { ColorPicker } from "@/components/color-picker"
import { NameDialog } from "@/components/name-dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useCreateList, useFolders, useMoveList, useUpdateList } from "@/features/lists/api"
import type { TaskList } from "@/lib/api/types"

const NO_FOLDER = "__none__"

type Props = { open: boolean; onOpenChange: (open: boolean) => void; list?: TaskList }

/** Create a list, or edit an existing one when `list` is given. */
export function ListDialog({ open, onOpenChange, list }: Props) {
  const navigate = useNavigate()
  const { data: folders = [] } = useFolders()
  const createList = useCreateList()
  const updateList = useUpdateList()
  const moveList = useMoveList()
  const [color, setColor] = useState<string | null>(null)
  const [folderId, setFolderId] = useState<string | null>(null)

  useEffect(() => {
    if (!open) return
    setColor(list?.color ?? null)
    setFolderId(list?.folder_id ?? null)
  }, [open, list])

  return (
    <NameDialog
      open={open}
      onOpenChange={onOpenChange}
      title={list ? "编辑清单" : "新建清单"}
      initialName={list?.name}
      placeholder="清单名称"
      onSubmit={(name) => {
        if (list) {
          updateList.mutate({ id: list.id, body: { name, color } })
          if (folderId !== list.folder_id) {
            // Folder changes go through the move endpoint; the list lands at the end of the folder.
            moveList.mutate({ id: list.id, body: { folder_id: folderId } })
          }
        } else {
          createList.mutate(
            { name, color, folder_id: folderId },
            { onSuccess: (created) => navigate(`/lists/${created.id}`) },
          )
        }
      }}
    >
      <div className="grid gap-2">
        <Label>颜色</Label>
        <ColorPicker value={color} onChange={setColor} />
      </div>
      {folders.length > 0 && (
        <div className="grid gap-2">
          <Label>文件夹</Label>
          <Select value={folderId ?? NO_FOLDER} onValueChange={(v) => setFolderId(v === NO_FOLDER ? null : v)}>
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NO_FOLDER}>无</SelectItem>
              {folders.map((f) => (
                <SelectItem key={f.id} value={f.id}>
                  {f.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
    </NameDialog>
  )
}
