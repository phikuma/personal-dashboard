import { toast } from "sonner"

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { useHandOff } from "@/features/agent/api"
import { AgentComposer } from "@/features/agent/execution-card"
import type { Task } from "@/lib/api/types"

/** Hand the whole task to the agent: it becomes a Codex project the agent starts on (§9.10). */
export function HandoffDialog({ task, open, onOpenChange }: { task: Task; open: boolean; onOpenChange: (open: boolean) => void }) {
  const handOff = useHandOff()
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>交给 Agent</DialogTitle>
          <DialogDescription>
            它会把「{task.title}」建成 Codex 项目，先开工。你可以在 ChatGPT 桌面版里打开这个远程项目接着做；做完的文件会交回到这里，由你验收。
          </DialogDescription>
        </DialogHeader>
        <AgentComposer
          placeholder="补充要求（可选）：重点、范围、交付物的格式…（⌘↩ 开始）"
          submitLabel="交出去"
          busy={handOff.isPending}
          onCancel={() => onOpenChange(false)}
          onSubmit={(message) =>
            handOff.mutate(
              { taskId: task.id, message },
              { onSuccess: () => onOpenChange(false), onError: (err) => toast.error(err.message) },
            )
          }
        />
      </DialogContent>
    </Dialog>
  )
}
