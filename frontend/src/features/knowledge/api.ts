import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import { toDateString } from "@/lib/dates"
import type { components } from "@/lib/api/schema"
import { isActive } from "@/features/agent/api"

type Schemas = components["schemas"]
export type Overview = Schemas["Overview"]
export type OverviewTopic = Schemas["OverviewTopic"]
export type TopicEdge = Schemas["TopicEdge"]
export type TopicDetail = Schemas["TopicDetail"]
export type KnowledgeStatus = Schemas["KnowledgeStatus"]
export type ReportKind = Schemas["ReportCreate"]["kind"]
export type Report = Schemas["ReportOut"]
export type OverviewWindow = 14 | 30 | 90

export const REPORT_LABELS: Record<ReportKind, string> = { personal: "个人回顾", work: "工作周报" }
export const STAGE_LABELS: Record<Schemas["KnowledgeProgress"]["stage"], string> = {
  extract: "抽取实体",
  merge: "合并与归纳主题",
  assign: "核验主题归属",
  summarize: "撰写来龙去脉",
}

const keys = {
  overview: (window: number) => ["knowledge", "overview", window] as const,
  topic: (id: string) => ["knowledge", "topic", id] as const,
  taskTopics: (id: string) => ["knowledge", "task", id] as const,
  reports: (start: string) => ["knowledge", "reports", start] as const,
}

/** Topics ranked by recent activity; polls while a knowledge run is in flight. */
export function useOverview(window: OverviewWindow) {
  return useQuery({
    queryKey: keys.overview(window),
    queryFn: () => unwrap(api.GET("/api/v1/overview", { params: { query: { window } } })),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.knowledge.run ? 4000 : false),
  })
}

export function useRefreshKnowledge() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/knowledge/refresh")),
    onSettled: () => qc.invalidateQueries({ queryKey: ["knowledge"] }),
  })
}

export function useTopic(id: string) {
  return useQuery({
    queryKey: keys.topic(id),
    queryFn: () => unwrap(api.GET("/api/v1/topics/{id}", { params: { path: { id } } })),
  })
}

export function useTaskTopics(taskId: string) {
  return useQuery({
    queryKey: keys.taskTopics(taskId),
    queryFn: () => unwrap(api.GET("/api/v1/tasks/{id}/topics", { params: { path: { id: taskId } } })),
  })
}

export function useTopicMembership(topicId: string) {
  const qc = useQueryClient()
  const onSettled = () => qc.invalidateQueries({ queryKey: ["knowledge"] })
  return {
    remove: useMutation({
      mutationFn: (taskId: string) =>
        unwrap(api.DELETE("/api/v1/topics/{id}/tasks/{task_id}", { params: { path: { id: topicId, task_id: taskId } } })),
      onSettled,
    }),
    add: useMutation({
      mutationFn: (taskId: string) =>
        unwrap(api.POST("/api/v1/topics/{id}/tasks", { params: { path: { id: topicId } }, body: { task_id: taskId } })),
      onSettled,
    }),
  }
}

/** The week's latest report of each kind, plus report runs in flight (polled until they finish). */
export function useWeekReports(start: Date) {
  const s = toDateString(start)
  return useQuery({
    queryKey: keys.reports(s),
    queryFn: () => unwrap(api.GET("/api/v1/reports", { params: { query: { start: s } } })),
    refetchInterval: (query) => (query.state.data?.runs.some(isActive) ? 3000 : false),
  })
}

export function useCreateReport() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ kind, start }: { kind: ReportKind; start: Date }) =>
      unwrap(api.POST("/api/v1/reports", { body: { kind, start: toDateString(start) } })),
    onSettled: (_data, _err, { start }) => qc.invalidateQueries({ queryKey: keys.reports(toDateString(start)) }),
  })
}
