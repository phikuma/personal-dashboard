import {
  FileArchiveIcon,
  FileAudioIcon,
  FileCodeIcon,
  FileIcon,
  FileImageIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  FileVideoIcon,
  FolderIcon,
  type LucideIcon,
} from "lucide-react"

export function formatSize(bytes: number | null | undefined): string {
  if (bytes == null) return ""
  if (bytes < 1024) return `${bytes} B`
  const units = ["KB", "MB", "GB", "TB"]
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`
}

const CODE = new Set([
  "js", "jsx", "ts", "tsx", "py", "rb", "go", "rs", "java", "kt", "c", "h", "cpp", "cs", "swift", "sh",
  "bash", "zsh", "sql", "json", "yaml", "yml", "toml", "ini", "conf", "cfg", "xml", "html", "css",
  "scss", "vue", "svelte", "lua", "r", "php", "pl", "dockerfile", "makefile", "env",
])
const TEXT = new Set(["txt", "log", "csv", "tsv", "rst", "tex", "srt", "vtt"])
const ARCHIVE = new Set(["zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar"])
const SHEET = new Set(["xls", "xlsx", "numbers", "ods"])

const ext = (name: string) => {
  const dot = name.lastIndexOf(".")
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : name.toLowerCase()
}

export type PreviewKind = "image" | "video" | "audio" | "pdf" | "markdown" | "text" | "none"

/** How a file is previewed; decided from its MIME type, falling back to the extension. */
export function previewKind(name: string, mime: string | null | undefined): PreviewKind {
  const e = ext(name)
  if (e === "md" || e === "markdown" || mime === "text/markdown") return "markdown"
  if (mime?.startsWith("image/")) return "image"
  if (mime?.startsWith("video/")) return "video"
  if (mime?.startsWith("audio/")) return "audio"
  if (mime === "application/pdf") return "pdf"
  if (mime?.startsWith("text/") || mime === "application/json" || CODE.has(e) || TEXT.has(e)) return "text"
  return "none"
}

export function fileIcon(name: string, isDir: boolean, mime: string | null | undefined): LucideIcon {
  if (isDir) return FolderIcon
  const e = ext(name)
  const kind = previewKind(name, mime)
  if (kind === "image") return FileImageIcon
  if (kind === "video") return FileVideoIcon
  if (kind === "audio") return FileAudioIcon
  if (ARCHIVE.has(e)) return FileArchiveIcon
  if (SHEET.has(e)) return FileSpreadsheetIcon
  if (CODE.has(e)) return FileCodeIcon
  if (kind === "text" || kind === "markdown" || kind === "pdf") return FileTextIcon
  return FileIcon
}
