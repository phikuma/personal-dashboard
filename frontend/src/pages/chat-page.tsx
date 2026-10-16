import { useEffect, useRef, useState, type KeyboardEvent } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { format, isToday } from "date-fns"
import { toast } from "sonner"
import {
  ArrowUpIcon,
  ChevronLeftIcon,
  CircleAlertIcon,
  LoaderCircleIcon,
  MoreHorizontalIcon,
  PencilLineIcon,
  PlusIcon,
  SquareIcon,
  SquarePenIcon,
  XIcon,
} from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Markdown } from "@/components/markdown"
import { NameDialog } from "@/components/name-dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { isActive, useAgentStatus, useCancelRun, type AgentRun } from "@/features/agent/api"
import {
  chatResult,
  useConversation,
  useConversations,
  useDeleteConversation,
  useRenameConversation,
  useReplyStream,
  useSendMessage,
  useStartConversation,
  type ChatAction,
  type ConversationSummary,
} from "@/features/chat/api"
import { useTask } from "@/features/tasks/api"
import { useSelectedTask } from "@/features/tasks/use-selected-task"
import { useIsMobile } from "@/hooks/use-mobile"
import { PageFrame } from "@/pages/task-page"

/** Web chat with the agent (ARCHITECTURE §9.12): ask, look things up, plan tasks. */
export function ChatPage() {
  const { conversationId } = useParams()
  const mobile = useIsMobile()
  const navigate = useNavigate()

  return (
    <PageFrame
      title="聊天"
      fullBleed
      actions={
        conversationId && (
          <Button variant="ghost" size="sm" onClick={() => navigate("/chat")}>
            <SquarePenIcon />
            新对话
          </Button>
        )
      }
    >
      <div className="flex h-full min-h-0">
        {(!mobile || !conversationId) && (
          <ConversationList
            activeId={conversationId}
            className={cn(mobile ? "min-h-0 flex-1" : "w-64 shrink-0 border-r")}
          />
        )}
        {mobile && !conversationId ? null : conversationId ? (
          <Thread key={conversationId} id={conversationId} />
        ) : (
          <NewChat />
        )}
      </div>
      {mobile && !conversationId && <NewChatComposer />}
    </PageFrame>
  )
}

function ConversationList({ activeId, className }: { activeId?: string; className?: string }) {
  const { data: conversations = [], isLoading } = useConversations()
  return (
    <nav className={cn("flex min-h-0 flex-col overflow-y-auto p-2", className)}>
      {!isLoading && conversations.length === 0 && (
        <p className="px-2 py-6 text-center text-sm text-muted-foreground">还没有对话</p>
      )}
      {conversations.map((c) => (
        <ConversationItem key={c.id} conversation={c} active={c.id === activeId} />
      ))}
    </nav>
  )
}

function ConversationItem({ conversation, active }: { conversation: ConversationSummary; active: boolean }) {
  const navigate = useNavigate()
  const rename = useRenameConversation()
  const remove = useDeleteConversation()
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const updated = new Date(conversation.updated_at)

  return (
    <div className={cn("group flex items-center rounded-md hover:bg-accent", active && "bg-accent")}>
      <Link to={`/chat/${conversation.id}`} className="flex min-w-0 flex-1 items-center gap-2 px-2 py-2 text-sm">
        <span className="truncate">{conversation.title}</span>
        {conversation.busy && <LoaderCircleIcon className="size-3.5 shrink-0 animate-spin text-muted-foreground" />}
        <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">
          {format(updated, isToday(updated) ? "HH:mm" : "M/d")}
        </span>
      </Link>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label="对话操作" className="mr-1 opacity-0 group-hover:opacity-100 max-md:opacity-100">
            <MoreHorizontalIcon />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => setRenaming(true)}>
            <PencilLineIcon />
            重命名
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onSelect={() => setDeleting(true)}>
            删除
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <NameDialog
        open={renaming}
        onOpenChange={setRenaming}
        title="重命名对话"
        initialName={conversation.title}
        onSubmit={(title) => rename.mutate({ id: conversation.id, title })}
      />
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="删除这个对话？"
        description="对话记录会一起删掉；它建的、改的任务不受影响。"
        onConfirm={() =>
          remove.mutate(conversation.id, {
            onSuccess: () => active && navigate("/chat"),
            onError: (err) => toast.error(err.message),
          })
        }
      />
    </div>
  )
}

/** Codex must be logged in and the runner online, or messages just wait in the queue. */
function AgentNotice() {
  const { data: status } = useAgentStatus()
  if (!status || (status.runner_online && status.auth_state !== "waiting_auth")) return null
  return (
    <p className="mx-auto mb-2 flex max-w-3xl items-center gap-1.5 px-3 text-xs text-muted-foreground">
      <CircleAlertIcon className="size-3.5" />
      {status.runner_online ? "Codex 登录已失效，消息会在重新登录后回复。" : "Agent 不在线，消息会排队等它回来。"}
      <Link to="/settings" className="underline">
        去设置
      </Link>
    </p>
  )
}

function Composer({
  onSend,
  busy,
  autoFocus,
  placeholder = "问点什么，或者让它帮你安排待办…",
  children,
}: {
  onSend: (message: string) => Promise<unknown>
  busy?: boolean
  autoFocus?: boolean
  placeholder?: string
  children?: React.ReactNode
}) {
  const [text, setText] = useState("")
  const [sending, setSending] = useState(false)
  const blocked = busy || sending || !text.trim()

  const send = async () => {
    if (blocked) return
    setSending(true)
    try {
      await onSend(text.trim())
      setText("")
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setSending(false)
    }
  }
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter sends; Shift+Enter is a new line; Enter that confirms an IME candidate does neither.
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="shrink-0 px-3 pt-1 pb-3 sm:px-6">
      <AgentNotice />
      <div className="mx-auto max-w-3xl rounded-xl border bg-background p-2 shadow-xs focus-within:ring-2 focus-within:ring-ring/40">
        {children}
        <div className="flex items-end gap-2">
          <Textarea
            value={text}
            autoFocus={autoFocus}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={placeholder}
            rows={1}
            className="max-h-48 min-h-9 resize-none border-0 bg-transparent px-1.5 shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          <Button size="icon-sm" aria-label="发送" disabled={blocked} onClick={() => void send()}>
            {sending ? <LoaderCircleIcon className="animate-spin" /> : <ArrowUpIcon />}
          </Button>
        </div>
      </div>
    </div>
  )
}

/** The composer for a new conversation, optionally about a task (`/chat?about=<task-id>`). */
function NewChatComposer() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const about = params.get("about")
  const { data: task } = useTask(about)
  const start = useStartConversation()

  return (
    <Composer
      autoFocus
      placeholder={task ? "想就这条任务聊点什么？" : undefined}
      onSend={async (message) => {
        const chat = await start.mutateAsync({ message, task_id: about })
        navigate(`/chat/${chat.id}`)
      }}
    >
      {task && (
        <div className="mb-1 flex items-center gap-1 px-1.5 text-xs text-muted-foreground">
          <span className="truncate">关于：{task.title}</span>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="不带这条任务"
            onClick={() =>
              setParams((prev) => {
                const next = new URLSearchParams(prev)
                next.delete("about")
                return next
              })
            }
          >
            <XIcon />
          </Button>
        </div>
      )}
    </Composer>
  )
}

function NewChat() {
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="flex flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
        <p className="text-lg font-medium">有什么可以帮你？</p>
        <p className="max-w-sm text-sm text-muted-foreground">
          可以查资料、问问最近做了什么，也可以直接说「明天下午三点提醒我开会」这样的待办。
        </p>
      </div>
      <NewChatComposer />
    </div>
  )
}

function Thread({ id }: { id: string }) {
  const { data: chat, isError } = useConversation(id)
  const send = useSendMessage()
  const mobile = useIsMobile()
  const bottom = useRef<HTMLDivElement>(null)
  const last = chat?.turns.at(-1)
  const stream = useReplyStream(last)

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" })
  }, [chat?.turns.length, stream.text, stream.status])

  if (isError) {
    return <p className="flex-1 py-16 text-center text-sm text-muted-foreground">对话不存在或已删除</p>
  }
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      {mobile && (
        <div className="flex items-center gap-1 border-b px-2 py-1">
          <Button variant="ghost" size="icon-sm" asChild>
            <Link to="/chat" aria-label="返回对话列表">
              <ChevronLeftIcon />
            </Link>
          </Button>
          <span className="truncate text-sm font-medium">{chat?.title}</span>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-3xl gap-6 px-3 py-4 sm:px-6">
          {chat?.turns.map((turn) => (
            <Turn
              key={turn.id}
              turn={turn}
              stream={turn.id === last?.id ? stream : undefined}
              onRetry={() => send.mutate({ id, message: turn.message ?? "" }, { onError: (err) => toast.error(err.message) })}
              canRetry={turn.id === last?.id && !chat.busy}
            />
          ))}
          <div ref={bottom} />
        </div>
      </div>
      <Composer busy={chat?.busy} onSend={(message) => send.mutateAsync({ id, message })} />
    </div>
  )
}

function Turn({
  turn,
  stream,
  onRetry,
  canRetry,
}: {
  turn: AgentRun
  stream?: { text: string; status: string | null }
  onRetry: () => void
  canRetry: boolean
}) {
  const cancel = useCancelRun()
  const result = chatResult(turn)
  const active = isActive(turn)
  const text = active ? stream?.text : result?.text

  return (
    <div className="grid gap-3">
      <div className="ml-auto max-w-[85%] rounded-2xl bg-muted px-3.5 py-2 text-sm whitespace-pre-wrap">{turn.message}</div>
      <div className="grid gap-2 text-sm">
        {text && <Markdown>{text}</Markdown>}
        {active && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <LoaderCircleIcon className="size-3.5 animate-spin" />
            {turn.status === "queued"
              ? "排队中…"
              : turn.status === "waiting_auth"
                ? "等待 Codex 重新登录…"
                : (stream?.status ?? (text ? "" : "正在思考…"))}
            <Button variant="ghost" size="xs" className="ml-auto" onClick={() => cancel.mutate(turn.id)}>
              <SquareIcon />
              停止
            </Button>
          </div>
        )}
        {!!result?.actions.length && <Actions actions={result.actions} />}
        {turn.status === "failed" && (
          <p className="flex items-center gap-2 text-red-500">
            {turn.error ?? "回复失败"}
            {canRetry && (
              <Button variant="ghost" size="xs" onClick={onRetry}>
                重新发送
              </Button>
            )}
          </p>
        )}
        {turn.status === "cancelled" && <p className="text-xs text-muted-foreground">已停止</p>}
      </div>
    </div>
  )
}

/** Tasks this turn created or changed; a click opens the task beside the chat. */
function Actions({ actions }: { actions: ChatAction[] }) {
  const [, select] = useSelectedTask()
  return (
    <div className="flex flex-wrap gap-1.5">
      {actions.map((a, i) =>
        a.error || !a.task_id ? (
          <span key={i} className="rounded-md bg-red-500/10 px-2 py-1 text-xs text-red-600">
            {a.tool === "create_task" ? "新建失败" : "修改失败"}：{a.error ?? "未知错误"}
          </span>
        ) : (
          <button
            key={i}
            type="button"
            onClick={() => select(a.task_id)}
            className="flex items-center gap-1 rounded-md border px-2 py-1 text-xs hover:bg-accent"
          >
            {a.tool === "create_task" ? <PlusIcon className="size-3" /> : <PencilLineIcon className="size-3" />}
            <span className="max-w-60 truncate">{a.title}</span>
          </button>
        ),
      )}
    </div>
  )
}
