import { useEffect } from "react"
import { useQuery } from "@tanstack/react-query"
import { ChevronLeftIcon, ChevronRightIcon, DownloadIcon, ExternalLinkIcon, XIcon } from "lucide-react"

import { Markdown } from "@/components/markdown"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { rawUrl, type DriveRoot } from "@/features/drive/api"
import { formatSize, previewKind } from "@/features/drive/format"

export type PreviewFile = { root: DriveRoot; path: string; name: string; mime: string | null; size: number | null }

const TEXT_LIMIT = 1024 * 1024

/** First megabyte of a text file, fetched with a Range request. */
function useText(url: string, enabled: boolean) {
  return useQuery({
    queryKey: ["drive", "text", url],
    enabled,
    staleTime: 0,
    queryFn: async () => {
      const response = await fetch(url, { headers: { Range: `bytes=0-${TEXT_LIMIT - 1}` } })
      if (!response.ok) throw new Error(`读取失败（${response.status}）`)
      const total = Number(response.headers.get("content-range")?.split("/")[1] ?? 0)
      const text = new TextDecoder().decode(await response.arrayBuffer())
      return { text, truncated: response.status === 206 && total > TEXT_LIMIT }
    },
  })
}

function Body({ file }: { file: PreviewFile }) {
  const url = rawUrl(file.root, file.path)
  const kind = previewKind(file.name, file.mime)
  const text = useText(url, kind === "markdown" || kind === "text")

  switch (kind) {
    case "image":
      return <img src={url} alt={file.name} className="m-auto max-h-full max-w-full object-contain" />
    case "video":
      return <video src={url} controls className="m-auto max-h-full max-w-full" />
    case "audio":
      return <audio src={url} controls className="m-auto w-full max-w-lg" />
    case "pdf":
      return <iframe src={url} title={file.name} className="h-full w-full rounded-md border-0 bg-white" />
    case "markdown":
    case "text":
      if (text.isLoading) return <Skeleton className="h-40 w-full" />
      if (text.error) return <p className="m-auto text-sm text-red-500">{text.error.message}</p>
      return (
        <div className="h-full w-full overflow-auto">
          {kind === "markdown" ? (
            <Markdown className="mx-auto max-w-3xl">{text.data!.text}</Markdown>
          ) : (
            <pre className="font-mono text-xs leading-relaxed break-all whitespace-pre-wrap">{text.data!.text}</pre>
          )}
          {text.data!.truncated && (
            <p className="mt-3 text-center text-xs text-muted-foreground">文件较大，只显示了前 1MB，完整内容请下载。</p>
          )}
        </div>
      )
    case "none":
      return (
        <div className="m-auto grid justify-items-center gap-3 text-sm text-muted-foreground">
          这种文件没法预览
          <Button asChild variant="outline" size="sm">
            <a href={rawUrl(file.root, file.path, true)}>
              <DownloadIcon />
              下载
            </a>
          </Button>
        </div>
      )
  }
}

type Props = {
  files: PreviewFile[]
  index: number | null
  onIndexChange: (index: number | null) => void
}

/** Full-size viewer for one file of a list; ← → step through the list. */
export function FilePreview({ files, index, onIndexChange }: Props) {
  const file = index === null ? null : files[index]
  const step = (d: number) => index !== null && onIndexChange((index + d + files.length) % files.length)

  useEffect(() => {
    if (index === null || files.length < 2) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowLeft") onIndexChange((index - 1 + files.length) % files.length)
      if (e.key === "ArrowRight") onIndexChange((index + 1) % files.length)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [index, files.length, onIndexChange])

  return (
    <Dialog open={!!file} onOpenChange={(open) => !open && onIndexChange(null)}>
      <DialogContent
        showCloseButton={false}
        className="flex h-[100dvh] max-h-none w-screen max-w-none flex-col gap-0 rounded-none p-0 sm:h-[90vh] sm:w-[min(90vw,72rem)] sm:max-w-none sm:rounded-xl"
      >
        {file && (
          <>
            <div className="flex h-12 shrink-0 items-center gap-1 border-b px-3">
              <div className="min-w-0 flex-1">
                <DialogTitle className="truncate text-sm">{file.name}</DialogTitle>
                <DialogDescription className="text-xs">
                  {formatSize(file.size)}
                  {files.length > 1 && ` · ${index! + 1}/${files.length}`}
                </DialogDescription>
              </div>
              {files.length > 1 && (
                <>
                  <Button variant="ghost" size="icon-sm" aria-label="上一个" onClick={() => step(-1)}>
                    <ChevronLeftIcon />
                  </Button>
                  <Button variant="ghost" size="icon-sm" aria-label="下一个" onClick={() => step(1)}>
                    <ChevronRightIcon />
                  </Button>
                </>
              )}
              <Button asChild variant="ghost" size="icon-sm" aria-label="在新标签页打开">
                <a href={rawUrl(file.root, file.path)} target="_blank" rel="noreferrer">
                  <ExternalLinkIcon />
                </a>
              </Button>
              <Button asChild variant="ghost" size="icon-sm" aria-label="下载">
                <a href={rawUrl(file.root, file.path, true)}>
                  <DownloadIcon />
                </a>
              </Button>
              <Button variant="ghost" size="icon-sm" aria-label="关闭" onClick={() => onIndexChange(null)}>
                <XIcon />
              </Button>
            </div>
            <div className="flex min-h-0 flex-1 p-4">
              <Body key={`${file.root}:${file.path}`} file={file} />
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
