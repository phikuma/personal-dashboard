import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import { invalidateTaskData } from "@/features/tasks/api"

type Schemas = components["schemas"]
export type DriveRoot = Schemas["DriveEntry"]["root"]
export type DriveEntry = Schemas["DriveEntry"]
export type TrashItem = Schemas["TrashItem"]
export type UploadSession = Schemas["UploadSession"]

/** Where "收进云盘" puts agent files unless told otherwise. */
export const IMPORT_DIR = "Agent 产出"
/** Where files uploaded from a task's attachment section go. */
export const ATTACHMENT_DIR = "附件"

export const driveKeys = {
  all: ["drive"] as const,
  list: (root: DriveRoot, path: string) => ["drive", "list", root, path] as const,
}

/** URL of a file's bytes; usable directly in <img>, <video>, <iframe> and download links. */
export function rawUrl(root: DriveRoot, path: string, download = false) {
  const params = new URLSearchParams({ root, path })
  if (download) params.set("download", "true")
  return `/api/v1/drive/raw?${params}`
}

/** In-app route of a drive folder. */
export const driveUrl = (root: DriveRoot | "trash", path = "") =>
  `/files/${root}${path ? "/" + path.split("/").map(encodeURIComponent).join("/") : ""}`

export const parentOf = (path: string) => path.split("/").slice(0, -1).join("/")
export const joinPath = (dir: string, name: string) => (dir ? `${dir}/${name}` : name)

export function useDriveList(root: DriveRoot, path: string) {
  return useQuery({
    queryKey: driveKeys.list(root, path),
    queryFn: () => unwrap(api.GET("/api/v1/drive/list", { params: { query: { root, path } } })),
    placeholderData: keepPreviousData,
  })
}

export function useDriveSearch(q: string) {
  return useQuery({
    queryKey: ["drive", "search", q],
    queryFn: () => unwrap(api.GET("/api/v1/drive/search", { params: { query: { q } } })),
    enabled: q.trim().length > 0,
    placeholderData: keepPreviousData,
  })
}

export function useTrash() {
  return useQuery({ queryKey: ["drive", "trash"], queryFn: () => unwrap(api.GET("/api/v1/drive/trash")) })
}

/** Drive changes can also change attachment lists and counts. */
function useInvalidateDrive() {
  const qc = useQueryClient()
  return () => Promise.all([qc.invalidateQueries({ queryKey: driveKeys.all }), invalidateTaskData(qc)])
}

export function useDriveMutations() {
  const invalidate = useInvalidateDrive()
  const opts = { onSettled: invalidate }
  return {
    mkdir: useMutation({
      mutationFn: (path: string) => unwrap(api.POST("/api/v1/drive/folders", { body: { path } })),
      ...opts,
    }),
    rename: useMutation({
      mutationFn: (body: { path: string; name: string }) => unwrap(api.POST("/api/v1/drive/rename", { body })),
      ...opts,
    }),
    move: useMutation({
      mutationFn: (body: { paths: string[]; to: string }) => unwrap(api.POST("/api/v1/drive/move", { body })),
      ...opts,
    }),
    remove: useMutation({
      mutationFn: (paths: string[]) => unwrap(api.POST("/api/v1/drive/delete", { body: { paths } })),
      ...opts,
    }),
    restore: useMutation({
      mutationFn: (id: string) =>
        unwrap(api.POST("/api/v1/drive/trash/{id}/restore", { params: { path: { id } } })),
      ...opts,
    }),
    purge: useMutation({
      mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/drive/trash/{id}", { params: { path: { id } } })),
      ...opts,
    }),
    emptyTrash: useMutation({ mutationFn: () => unwrap(api.DELETE("/api/v1/drive/trash")), ...opts }),
    importFromAgent: useMutation({
      mutationFn: (body: { path: string; to?: string }) => unwrap(api.POST("/api/v1/drive/import", { body })),
      ...opts,
    }),
  }
}

export function useAttachments(taskId: string, enabled = true) {
  return useQuery({
    queryKey: ["task", taskId, "attachments"],
    queryFn: () =>
      unwrap(api.GET("/api/v1/tasks/{id}/attachments", { params: { path: { id: taskId } } })),
    enabled,
  })
}

export function useAttachmentMutations(taskId: string) {
  const invalidate = useInvalidateDrive()
  return {
    attach: useMutation({
      mutationFn: (fileId: string) =>
        unwrap(
          api.POST("/api/v1/tasks/{id}/attachments", { params: { path: { id: taskId } }, body: { file_id: fileId } }),
        ),
      onSettled: invalidate,
    }),
    detach: useMutation({
      mutationFn: (fileId: string) =>
        unwrap(
          api.DELETE("/api/v1/tasks/{id}/attachments/{file_id}", {
            params: { path: { id: taskId, file_id: fileId } },
          }),
        ),
      onSettled: invalidate,
    }),
  }
}
