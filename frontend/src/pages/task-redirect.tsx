import { Navigate, useParams } from "react-router"

import { useLists } from "@/features/lists/api"
import { useTask } from "@/features/tasks/api"

/** Deep link target (e.g. from a Bark push): /tasks/:taskId → the task's list with it selected. */
export function TaskRedirect() {
  const { taskId = "" } = useParams()
  const { data: task, isError } = useTask(taskId)
  const { data: lists } = useLists()

  if (isError) return <Navigate to="/today" replace />
  if (!task || !lists) return null
  const inbox = lists.find((l) => l.is_inbox)
  const base = task.list_id === inbox?.id ? "/inbox" : `/lists/${task.list_id}`
  return <Navigate to={`${base}?task=${task.id}`} replace />
}
