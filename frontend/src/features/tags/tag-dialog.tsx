import { useEffect, useState } from "react"

import { ColorPicker } from "@/components/color-picker"
import { NameDialog } from "@/components/name-dialog"
import { Label } from "@/components/ui/label"
import { useCreateTag, useUpdateTag } from "@/features/tags/api"
import type { Tag } from "@/lib/api/types"

type Props = { open: boolean; onOpenChange: (open: boolean) => void; tag?: Tag }

export function TagDialog({ open, onOpenChange, tag }: Props) {
  const createTag = useCreateTag()
  const updateTag = useUpdateTag()
  const [color, setColor] = useState<string | null>(null)

  useEffect(() => {
    if (open) setColor(tag?.color ?? null)
  }, [open, tag])

  return (
    <NameDialog
      open={open}
      onOpenChange={onOpenChange}
      title={tag ? "编辑标签" : "新建标签"}
      initialName={tag?.name}
      placeholder="标签名称"
      onSubmit={(name) =>
        tag ? updateTag.mutate({ id: tag.id, body: { name, color } }) : createTag.mutate({ name, color })
      }
    >
      <div className="grid gap-2">
        <Label>颜色</Label>
        <ColorPicker value={color} onChange={setColor} />
      </div>
    </NameDialog>
  )
}
