import { useCallback } from "react"
import { useSearchParams } from "react-router"

/** The task shown in the detail pane lives in the URL (`?task=<id>`) so links and Back work. */
export function useSelectedTask() {
  const [params, setParams] = useSearchParams()
  const selectedId = params.get("task")
  const select = useCallback(
    (id: string | null) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          if (id) next.set("task", id)
          else next.delete("task")
          return next
        },
        { replace: !!selectedId && !!id },
      ),
    [setParams, selectedId],
  )
  return [selectedId, select] as const
}
