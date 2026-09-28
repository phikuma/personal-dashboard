import { createElement } from "react"

import { fileIcon } from "@/features/drive/format"

/** Icon for a drive entry by type. */
export function FileIcon({
  name,
  isDir = false,
  mime = null,
  className,
}: {
  name: string
  isDir?: boolean
  mime?: string | null
  className?: string
}) {
  return createElement(fileIcon(name, isDir, mime), { className })
}
