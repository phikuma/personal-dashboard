import { create } from "zustand"

import { ApiError, api, unwrap } from "@/lib/api/client"
import { queryClient } from "@/lib/query-client"
import { joinPath, type DriveEntry, type UploadSession } from "@/features/drive/api"

/** Upload queue (ARCHITECTURE §8.4): chunked, resumable, survives page navigation. */

export type UploadStatus = "queued" | "uploading" | "paused" | "done" | "error" | "cancelled"

export type UploadItem = {
  key: string
  file: File
  dir: string
  name: string
  status: UploadStatus
  loaded: number
  error?: string
  entry?: DriveEntry
  onDone?: (entry: DriveEntry) => void
}

type Store = {
  items: UploadItem[]
  add: (files: { file: File; dir: string; onDone?: (entry: DriveEntry) => void }[]) => void
  pause: (key: string) => void
  resume: (key: string) => void
  cancel: (key: string) => void
  clearFinished: () => void
}

const FILES_AT_ONCE = 2
const CHUNKS_AT_ONCE = 3
/** In-flight chunk requests per upload, aborted on pause/cancel. */
const inflight = new Map<string, Set<XMLHttpRequest>>()
let counter = 0

export const useUploads = create<Store>((set, get) => ({
  items: [],
  add: (files) => {
    set((s) => ({
      items: [
        ...s.items,
        ...files.map(({ file, dir, onDone }) => ({
          key: `u${++counter}`,
          file,
          dir,
          name: file.name,
          status: "queued" as const,
          loaded: 0,
          onDone,
        })),
      ],
    }))
    pump()
  },
  pause: (key) => {
    abort(key)
    patch(key, { status: "paused" })
    pump()
  },
  resume: (key) => {
    patch(key, { status: "queued", error: undefined })
    pump()
  },
  cancel: (key) => {
    const item = get().items.find((i) => i.key === key)
    abort(key)
    patch(key, { status: "cancelled" })
    if (item) void discardSession(item)
    pump()
  },
  clearFinished: () =>
    set((s) => ({ items: s.items.filter((i) => !["done", "cancelled"].includes(i.status)) })),
}))

function patch(key: string, values: Partial<UploadItem>) {
  useUploads.setState((s) => ({ items: s.items.map((i) => (i.key === key ? { ...i, ...values } : i)) }))
}

const current = (key: string) => useUploads.getState().items.find((i) => i.key === key)

function abort(key: string) {
  for (const xhr of inflight.get(key) ?? []) xhr.abort()
  inflight.delete(key)
}

function pump() {
  const { items } = useUploads.getState()
  let running = items.filter((i) => i.status === "uploading").length
  for (const item of items) {
    if (running >= FILES_AT_ONCE) break
    if (item.status !== "queued") continue
    running++
    patch(item.key, { status: "uploading" })
    void run(item.key)
  }
}

/** Remembered sessions let a re-picked file continue where it stopped, even after a reload. */
const sessionKey = (item: UploadItem) =>
  `pd-upload:${joinPath(item.dir, item.name)}:${item.file.size}:${item.file.lastModified}`

function remember(item: UploadItem, id: string | null) {
  try {
    if (id) localStorage.setItem(sessionKey(item), id)
    else localStorage.removeItem(sessionKey(item))
  } catch {
    // No storage: uploads still work, they just can't resume after a reload.
  }
}

function remembered(item: UploadItem) {
  try {
    return localStorage.getItem(sessionKey(item))
  } catch {
    return null
  }
}

async function discardSession(item: UploadItem) {
  const id = remembered(item)
  remember(item, null)
  if (id) await api.DELETE("/api/v1/drive/uploads/{id}", { params: { path: { id } } }).catch(() => {})
}

async function openSession(item: UploadItem): Promise<UploadSession> {
  const saved = remembered(item)
  if (saved) {
    try {
      return await unwrap(api.GET("/api/v1/drive/uploads/{id}", { params: { path: { id: saved } } }))
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) throw err
    }
  }
  const session = await unwrap(
    api.POST("/api/v1/drive/uploads", { body: { dir: item.dir, name: item.name, size: item.file.size } }),
  )
  remember(item, session.id)
  return session
}

function putChunk(key: string, session: UploadSession, n: number, onProgress: (bytes: number) => void) {
  const item = current(key)!
  const start = n * session.chunk_size
  const blob = item.file.slice(start, Math.min(start + session.chunk_size, item.file.size))
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const set = inflight.get(key) ?? new Set()
    inflight.set(key, set.add(xhr))
    xhr.open("PUT", `/api/v1/drive/uploads/${session.id}/chunks/${n}`)
    xhr.setRequestHeader("Content-Type", "application/octet-stream")
    xhr.upload.onprogress = (e) => onProgress(e.loaded)
    xhr.onload = () => {
      set.delete(xhr)
      if (xhr.status >= 200 && xhr.status < 300) resolve()
      else reject(new Error(`分片 ${n + 1} 上传失败（${xhr.status}）`))
    }
    xhr.onerror = () => {
      set.delete(xhr)
      reject(new Error("网络错误"))
    }
    xhr.onabort = () => {
      set.delete(xhr)
      reject(new DOMException("aborted", "AbortError"))
    }
    xhr.send(blob)
  })
}

async function run(key: string) {
  const item = current(key)!
  try {
    const session = await openSession(item)
    const done = new Set(session.received)
    const chunkBytes = (n: number) => Math.min(session.chunk_size, item.file.size - n * session.chunk_size)
    let confirmed = [...done].reduce((sum, n) => sum + chunkBytes(n), 0)
    const partial = new Map<number, number>()
    const report = () =>
      patch(key, { loaded: confirmed + [...partial.values()].reduce((a, b) => a + b, 0) })
    report()

    const todo = Array.from({ length: session.chunk_count }, (_, n) => n).filter((n) => !done.has(n))
    const worker = async () => {
      for (let n = todo.shift(); n !== undefined; n = todo.shift()) {
        if (current(key)?.status !== "uploading") return
        await putChunk(key, session, n, (bytes) => {
          partial.set(n, bytes)
          report()
        })
        partial.delete(n)
        confirmed += chunkBytes(n)
        report()
      }
    }
    await Promise.all(Array.from({ length: CHUNKS_AT_ONCE }, worker))
    if (current(key)?.status !== "uploading") return

    const entry = await unwrap(
      api.POST("/api/v1/drive/uploads/{id}/complete", { params: { path: { id: session.id } } }),
    )
    remember(item, null)
    patch(key, { status: "done", loaded: item.file.size, entry })
    item.onDone?.(entry)
    void queryClient.invalidateQueries({ queryKey: ["drive"] })
  } catch (err) {
    // Pause and cancel abort requests on purpose; their status is already set.
    if (err instanceof DOMException && err.name === "AbortError") return
    if (current(key)?.status === "uploading") patch(key, { status: "error", error: (err as Error).message })
  } finally {
    inflight.delete(key)
    pump()
  }
}

/** A file picked from a folder: `relDir` is its folder inside the picked/dropped tree. */
export type TreeFile = { file: File; relDir: string }

/** Files dropped onto the page, walking into dropped folders. */
export async function droppedFiles(data: DataTransfer): Promise<TreeFile[]> {
  const entries = [...data.items].flatMap((item) => {
    const entry = item.webkitGetAsEntry?.()
    return entry ? [entry] : []
  })
  if (!entries.length) return [...data.files].map((file) => ({ file, relDir: "" }))
  const out: TreeFile[] = []
  const walk = async (entry: FileSystemEntry, dir: string): Promise<void> => {
    if (entry.isFile) {
      const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject))
      out.push({ file, relDir: dir })
    } else if (entry.isDirectory) {
      const reader = (entry as FileSystemDirectoryEntry).createReader()
      const sub = joinPath(dir, entry.name)
      // readEntries returns results in batches until an empty one.
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject))
        if (!batch.length) break
        for (const child of batch) await walk(child, sub)
      }
    }
  }
  for (const entry of entries) await walk(entry, "")
  return out
}

/** Files from an <input webkitdirectory>. */
export function pickedFolderFiles(files: FileList): TreeFile[] {
  return [...files].map((file) => ({ file, relDir: file.webkitRelativePath.split("/").slice(0, -1).join("/") }))
}

/** Create the folders a tree needs under `base` (existing ones are fine), then queue the files. */
export async function uploadTree(base: string, files: TreeFile[]) {
  const dirs = [...new Set(files.flatMap((f) => (f.relDir ? prefixes(f.relDir) : [])))].sort(
    (a, b) => a.split("/").length - b.split("/").length,
  )
  for (const dir of dirs) {
    try {
      await unwrap(api.POST("/api/v1/drive/folders", { body: { path: joinPath(base, dir) } }))
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 409)) throw err
    }
  }
  useUploads.getState().add(files.map((f) => ({ file: f.file, dir: joinPath(base, f.relDir) })))
}

/** "a/b/c" → ["a", "a/b", "a/b/c"] */
function prefixes(path: string) {
  const parts = path.split("/")
  return parts.map((_, i) => parts.slice(0, i + 1).join("/"))
}
