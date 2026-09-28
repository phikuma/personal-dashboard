# 本机 Codex 经 VPS 代理

本机网络访问不了 OpenAI 时，让本机的 Codex CLI 通过 VPS 出网。这和待办系统无关，只是复用同一台 VPS。

```
本机 codex ──HTTPS_PROXY──▶ 127.0.0.1:8118（本机端口）
                              │  链路 A：SSH 端口转发
                              │  链路 B：Cloudflare Tunnel（TCP）
                              ▼
                     VPS 127.0.0.1:8118（tinyproxy）──▶ OpenAI
```

## 为什么这样做

- **用正向代理，不用 base_url 中转。** 本机 Codex 用 ChatGPT 账号登录，会访问好几个域名：登录、刷新 token 用一个，模型请求走 chatgpt.com 后端。改 base_url 只能覆盖其中一个，登录态一刷新就会失败。正向代理让所有请求都从 VPS 出去。
- **用 HTTP 代理，不用 SOCKS5。** Codex 的流式请求和 WebSocket 对 SOCKS5 支持不稳定，所以 `ssh -D` 不适合。

## 1. VPS：HTTP 代理

安装 tinyproxy：

```sh
sudo apt install tinyproxy
```

编辑 `/etc/tinyproxy/tinyproxy.conf`，确保有下面三行（已有的同名配置改掉，不要重复）：

```
Port 8118
Listen 127.0.0.1
Allow 127.0.0.1
```

**`Listen 127.0.0.1` 必须写。** 不写的话 tinyproxy 会监听所有网卡，变成对公网开放的代理，很快会被扫到并被滥用。

启动并验证：

```sh
sudo systemctl enable --now tinyproxy
sudo systemctl restart tinyproxy
curl -x http://127.0.0.1:8118 -s -o /dev/null -w '%{http_code}\n' https://api.openai.com/v1/models
```

输出 `401` 就说明代理能通到 OpenAI：没带 key，所以返回未授权。

## 2. 本机到 VPS 的链路（二选一）

两条链路最终都会在本机的 `127.0.0.1:8118` 上得到一个代理端口。

### 链路 A：SSH 端口转发

适合临时用，不需要任何额外配置：

```sh
ssh -N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes \
    -L 8118:127.0.0.1:8118 <user>@<vps>
```

保持这个终端开着就行。缺点：从境内到境外的 SSH 长连接、跑大流量，容易被限速，严重时 VPS 的 IP 会被封。

### 链路 B：Cloudflare Tunnel（推荐）

复用已有的 cloudflared。VPS 的 IP 不直接暴露，外面看到的只是连 Cloudflare 的 HTTPS。代价是 Cloudflare 免费版在境内的速度看运气。

**VPS 端**：给 tunnel 加一个 TCP 主机名。

如果 tunnel 用本地配置文件管理，就在 `config.yml` 的 ingress 里、兜底规则之前加一条：

```yaml
ingress:
  # ……已有的规则……
  - hostname: proxy.example.com
    service: tcp://127.0.0.1:8118
  - service: http_status:404
```

然后执行：

```sh
cloudflared tunnel route dns <tunnel-name> proxy.example.com
sudo systemctl restart cloudflared
```

如果 tunnel 在 Zero Trust 控制台里管理，就在 Tunnel 的 Public hostname 里新增 `proxy.example.com`，服务类型选 TCP，地址填 `127.0.0.1:8118`。

这里要写 `127.0.0.1`，不要写 `localhost`。`localhost` 可能被解析成 IPv6 的 `::1`，而 tinyproxy 只监听 IPv4，连接会被拒绝。

**Access**：在 Zero Trust 里为 `proxy.example.com` 建一个 Self-hosted 应用，策略只允许你的邮箱。会话时长设长一些（比如 1 个月），不然本机要频繁重新登录。

**本机端**：

```sh
brew install cloudflared
cloudflared access tcp --hostname proxy.example.com --url 127.0.0.1:8118
```

第一次运行会打开浏览器完成 Access 登录，之后会缓存凭据。和链路 A 一样，这个进程要一直开着。嫌麻烦可以做成 launchd 常驻服务。

## 3. 本机 Codex

在 `~/.zshrc` 里加：

```sh
alias codex='HTTPS_PROXY=http://127.0.0.1:8118 HTTP_PROXY=http://127.0.0.1:8118 command codex'
```

这样只有 codex 这个进程走代理，不影响其他程序。Codex 执行的命令会继承这两个变量，所以它跑 `npm install`、`pip install` 时也会走 VPS。

先验证链路通了：

```sh
curl -x http://127.0.0.1:8118 -s -o /dev/null -w '%{http_code}\n' https://api.openai.com/v1/models
```

输出 `401` 即可。

然后登录：

```sh
codex login --device-auth
codex login status
```

`--device-auth` 会打印一个验证链接和验证码，在任意能访问 OpenAI 的设备上打开链接完成验证即可。

**VS Code 里的 Codex 插件**不读 shell 的 alias。需要让 VS Code 进程本身带上代理变量，比如从终端这样启动：

```sh
HTTPS_PROXY=http://127.0.0.1:8118 HTTP_PROXY=http://127.0.0.1:8118 code .
```

## 注意事项

- **本机要单独登录，不要拷贝 VPS 上 runner 的 `auth.json`。** Codex 的 refresh token 只能用一次、每次续期都会轮换，两边共用同一份凭据会互相作废（`refresh_token_reused`）。同理，也不要在 VPS 上用 runner 的 `CODEX_HOME` 跑交互式 Codex。见 [ARCHITECTURE.md §9.8](ARCHITECTURE.md#98-登录态运维)。
- **额度是共用的。** 本机写代码和 VPS 上的 agent 用同一个 ChatGPT 账号，订阅额度和限流算在一起。
- **账号风险要自己权衡。** 中国大陆不在 OpenAI 的支持地区，经 VPS 出口访问能用，但有被封号的风险。

## 排障

| 现象 | 排查 |
|---|---|
| VPS 上 `curl` 测试失败 | `systemctl status tinyproxy`；检查 `Port`、`Listen` 配置 |
| 本机 `curl` 测试失败，VPS 上正常 | 检查链路进程是否还在运行；链路 B 检查 ingress 是否为 `tcp://127.0.0.1:8118` |
| `cloudflared access tcp` 连上后立刻断开 | Access 会话过期，重新运行完成登录 |
| `curl` 正常，Codex 仍报网络错误 | `type codex` 确认 alias 生效；IDE 插件见上面的单独说明 |
| SSH 链路频繁断开 | 换成链路 B |
| 报 `refresh_token_reused` | 有两处在共用同一份凭据，找出来分开，然后重新 `codex login` |
