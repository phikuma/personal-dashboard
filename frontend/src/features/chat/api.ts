import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import type { ResponseOf, paths } from "@/lib/api/types"
import { isActive, type AgentRun } from "@/features/agent/api"
import { invalidateTaskData } from "@/features/tasks/api"

export type Conversation = ResponseOf<paths["/api/v1/conversations/{id}"]["get"]>
export type ConversationSummary = ResponseOf<paths["/api/v1/conversations"]["get"]>[number]
export type ChatResult = components["schemas"]["ChatResult"]
export type ChatAction = components["schemas"]["ChatAction"]

export const chatResult = (run: AgentRun) => (run.result as ChatResult | null) ?? null

export function useConversations() {
  return useQuery({
    queryKey: ["conversations"],
    queryFn: () => unwrap(api.GET("/api/v1/conversations")),
  })
}

/** One conversation with its turns; polls while a reply is queued or being written. */
export function useConversation(id: string | undefined) {
  return useQuery({
    queryKey: ["conversations", id],
    queryFn: () => unwrap(api.GET("/api/v1/conversations/{id}", { params: { path: { id: id! } } })),
    enabled: !!id,
    refetchInterval: (query) => (query.state.data?.busy ? 2000 : false),
  })
}

function useInvalidateChat() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: ["conversations"] })
}

export function useStartConversation() {
  const invalidate = useInvalidateChat()
  return useMutation({
    mutationFn: (body: { message: string; task_id?: string | null }) =>
      unwrap(api.POST("/api/v1/conversations", { body })),
    onSettled: invalidate,
  })
}

export function useSendMessage() {
  const invalidate = useInvalidateChat()
  return useMutation({
    mutationFn: ({ id, message }: { id: string; message: string }) =>
      unwrap(api.POST("/api/v1/conversations/{id}/messages", { params: { path: { id } }, body: { message } })),
    onSettled: invalidate,
  })
}

export function useRenameConversation() {
  const invalidate = useInvalidateChat()
  return useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      unwrap(api.PATCH("/api/v1/conversations/{id}", { params: { path: { id } }, body: { title } })),
    onSettled: invalidate,
  })
}

export function useDeleteConversation() {
  const invalidate = useInvalidateChat()
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/conversations/{id}", { params: { path: { id } } })),
    onSettled: invalidate,
  })
}

type StreamItem = { type?: string; tool?: string; text?: string; id?: string }

const TOOL_LABELS: Record<string, string> = {
  search_tasks: "查找任务",
  get_task: "读取任务",
  create_task: "新建任务",
  update_task: "修改任务",
  review: "查看回顾",
  list_topics: "查看主题",
  get_topic: "查看主题",
}

function activity(item: StreamItem) {
  switch (item.type) {
    case "mcpToolCall":
      return `正在${TOOL_LABELS[item.tool ?? ""] ?? item.tool}…`
    case "webSearch":
      return "正在搜索网页…"
    case "commandExecution":
      return "正在运行命令…"
    case "reasoning":
      return "正在思考…"
    default:
      return null
  }
}

/**
 * The reply of an in-flight chat turn as it streams: message text so far and what the agent is
 * doing right now. When the turn ends, the conversation and any tasks it touched are refetched.
 */
export function useReplyStream(run: AgentRun | undefined) {
  const qc = useQueryClient()
  const runId = run && isActive(run) ? run.id : null
  const [messages, setMessages] = useState<{ id: string; text: string }[]>([])
  const [status, setStatus] = useState<string | null>(null)

  useEffect(() => {
    setMessages([])
    setStatus(null)
    if (!runId) return
    const append = (id: string, text: string, replace = false) =>
      setMessages((prev) => {
        const found = prev.find((m) => m.id === id)
        if (!found) return [...prev, { id, text }]
        return prev.map((m) => (m.id === id ? { id, text: replace ? text : m.text + text } : m))
      })
    const source = new EventSource(`/api/v1/agent/runs/${runId}/events`)
    source.onmessage = (e) => {
      try {
        const { method, payload } = JSON.parse(e.data) as { method: string; payload: Record<string, unknown> }
        const item = (payload.item ?? {}) as StreamItem
        if (method === "item/agentMessage/delta") append(payload.itemId as string, payload.delta as string)
        else if (method === "item/started") setStatus(activity(item))
        else if (method === "item/completed") {
          setStatus(null)
          if (item.type === "agentMessage" && item.id) append(item.id, item.text ?? "", true)
        }
      } catch {
        // ignore malformed lines
      }
    }
    source.addEventListener("end", () => {
      source.close()
      void qc.invalidateQueries({ queryKey: ["conversations"] })
      void invalidateTaskData(qc)
    })
    return () => source.close()
  }, [runId, qc])

  return { text: messages.map((m) => m.text).join("\n\n"), status }
}
