import { useEffect, useRef } from "react"
import { formatDistanceToNow } from "date-fns"
import { zhCN } from "date-fns/locale"
import { toast } from "sonner"
import { CopyIcon, ExternalLinkIcon } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { loginInFlight, useAgentLogin, useAgentStatus } from "@/features/agent/api"

const AUTH_TEXT = { ok: "已登录", waiting_auth: "未登录或登录已失效", unknown: "状态未知" } as const

function Dot({ on }: { on: boolean }) {
  return <span className={cn("inline-block size-2 rounded-full", on ? "bg-emerald-500" : "bg-muted-foreground/40")} />
}

/** Runner health and the Codex device-code login flow. */
export function AgentSettings() {
  const loggingIn = useRef(false)
  const { data: s } = useAgentStatus()
  const inFlight = loginInFlight(s)
  const login = useAgentLogin()

  useEffect(() => {
    if (!s) return
    if (inFlight) loggingIn.current = true
    else if (loggingIn.current) {
      loggingIn.current = false
      if (s.login_state === "succeeded") toast.success("Codex 登录成功")
      else if (s.login_state === "failed") toast.error(s.login_error ?? "Codex 登录失败")
    }
  }, [s, inFlight])

  if (!s) return null
  const canLogin = s.runner_online && s.auth_state !== "ok" && !inFlight

  return (
    <section className="grid gap-3">
      <h2 className="text-sm font-medium">Agent</h2>
      <div className="grid gap-2 rounded-lg border p-3 text-sm">
        <div className="flex items-center gap-2">
          <Dot on={s.runner_online} />
          <span>Runner {s.runner_online ? "在线" : "离线"}</span>
          {s.heartbeat_at && (
            <span className="text-xs text-muted-foreground">
              · 心跳 {formatDistanceToNow(new Date(s.heartbeat_at), { locale: zhCN, addSuffix: true })}
            </span>
          )}
          <span className="ml-auto text-xs text-muted-foreground">
            排队 {s.queued} · 运行 {s.running}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Dot on={s.auth_state === "ok"} />
          <span>Codex {AUTH_TEXT[s.auth_state]}</span>
          {s.account_email && <span className="text-xs text-muted-foreground">· {s.account_email}</span>}
          <Button
            type="button"
            size="xs"
            variant="outline"
            className="ml-auto"
            disabled={!canLogin || login.isPending}
            onClick={() => login.mutate(undefined, { onError: (err) => toast.error(err.message) })}
          >
            登录 Codex
          </Button>
        </div>

        {inFlight && (
          <div className="grid gap-2 rounded-md bg-muted/60 p-3">
            {s.login_url && s.login_code ? (
              <>
                <p className="text-xs text-muted-foreground">在能访问 OpenAI 的设备上打开链接，输入下面的验证码：</p>
                <div className="flex items-center gap-3">
                  <span className="font-mono text-2xl tracking-widest">{s.login_code}</span>
                  <Button
                    type="button"
                    size="icon-xs"
                    variant="ghost"
                    aria-label="复制验证码"
                    onClick={() => navigator.clipboard.writeText(s.login_code ?? "").then(() => toast.success("已复制"))}
                  >
                    <CopyIcon />
                  </Button>
                </div>
                <a href={s.login_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-sm underline">
                  {s.login_url}
                  <ExternalLinkIcon className="size-3.5" />
                </a>
              </>
            ) : (
              <p className="text-xs text-muted-foreground">正在向 Codex 申请验证码…</p>
            )}
          </div>
        )}
        {!s.runner_online && (
          <p className="text-xs text-muted-foreground">
            Runner 没有运行。本地开发时在 backend 目录执行 <code>uv run python -m app.runner</code>。
          </p>
        )}
      </div>
    </section>
  )
}
