# 部署手册

在 VPS 上首次上线和日常发布的步骤。架构见 [ARCHITECTURE.md §6](ARCHITECTURE.md#6-部署)。

以下假设：Debian/Ubuntu VPS、已装好 cloudflared 并有一个 tunnel、域名托管在 Cloudflare。文中的 `todo.example.com`、`<you>/<repo>` 换成你自己的。

```
浏览器 ──▶ Cloudflare（Access 登录）──▶ cloudflared ──▶ 127.0.0.1:8000 pd-app（uvicorn）
                                                         └─ /srv/pd/data/app.db ──litestream──▶ R2
```

## 1. 代码和运行用户

代码需要一个 VPS 能拉取的 git 远端，比如 GitHub 私有仓库。

```sh
sudo useradd --system --create-home --shell /bin/bash pd
sudo mkdir -p /srv/pd && sudo chown pd:pd /srv/pd

sudo -iu pd
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub   # 在 GitHub 仓库 Settings → Deploy keys 里添加（只读即可）
git clone git@github.com:<you>/<repo>.git /srv/pd
```

## 2. 安装工具

```sh
# git、Codex 沙箱用的 bubblewrap、备份用的 restic、agent 读文档用的 pdftotext 和 pandoc
sudo apt install -y git bubblewrap restic poppler-utils pandoc

# node（系统级，用 root 或 sudo）
curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
sudo apt install -y nodejs

# uv（装在 pd 用户下）
sudo -iu pd
curl -LsSf https://astral.sh/uv/install.sh | sh
```

确认 Codex 沙箱能用（agent 的命令都在只读沙箱里运行，靠它挡住写入）：

```sh
bwrap --unshare-user --ro-bind / / true && echo ok
```

输出 `ok` 就行。报 `Operation not permitted` 或 `setting up uid map: Permission denied` 的话：

- OpenVZ/LXC 类的 VPS 不支持，需要换 KVM 的。
- Ubuntu 23.10 及以后默认用 AppArmor 限制非特权 user namespace。只给 bwrap 放行，其他程序仍受限制（Ubuntu 24.04 上已实测）：

  ```sh
  sudo tee /etc/apparmor.d/bwrap <<'EOF'
  abi <abi/4.0>,
  include <tunables/global>

  profile bwrap /usr/bin/bwrap flags=(unconfined) {
    userns,

    include if exists <local/bwrap>
  }
  EOF
  sudo apparmor_parser -r /etc/apparmor.d/bwrap
  ```

  Codex 优先用系统的 `/usr/bin/bwrap`，所以前面的 `apt install bubblewrap` 不能省。

## 3. 配置和 systemd 服务

```sh
sudo mkdir -p /etc/pd
sudo cp /srv/pd/deploy/app.env.example /etc/pd/app.env
sudo chown root:pd /etc/pd/app.env && sudo chmod 640 /etc/pd/app.env
sudo nano /etc/pd/app.env           # 填 PD_PUBLIC_BASE_URL；PD_CODEX_HOME 保持默认即可

sudo cp /srv/pd/deploy/systemd/pd-{app,runner}.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable pd-app pd-runner

# 允许 pd 用户在部署脚本里重启服务
sudo tee /etc/sudoers.d/pd-deploy <<'EOF'
pd ALL=(root) NOPASSWD: /usr/bin/systemctl restart pd-app pd-runner
EOF
sudo chmod 440 /etc/sudoers.d/pd-deploy
```

## 4. 第一次部署

```sh
sudo -iu pd /srv/pd/deploy/deploy.sh
```

脚本会依次拉代码、装后端依赖、跑数据库迁移、构建前端、给 agent 装文档工具、重启服务，最后检查服务是否起来。看到 `==> up: ...` 就说明成功了。

本机验证：`curl http://127.0.0.1:8000/api/v1/lists` 应该返回一个只有「收集箱」的列表。

## 5. Cloudflare

**Tunnel**：给 tunnel 加一个主机名 `todo.example.com`，指向 `http://127.0.0.1:8000`。

- 用本地配置文件管理 tunnel 的：参考 [deploy/cloudflared/config.example.yml](../deploy/cloudflared/config.example.yml)，改完后执行 `cloudflared tunnel route dns <tunnel> todo.example.com` 和 `sudo systemctl restart cloudflared`。
- 在 Zero Trust 控制台管理的：Networks → Tunnels → 你的 tunnel → Public hostname → 新增。

**Access**：Zero Trust → Access → Applications → Add → Self-hosted。

- 域名填 `todo.example.com`。
- 策略：Allow，Include → Emails → 你的邮箱。
- Session duration 设长一些（比如 1 个月），不然手机上的 PWA 会频繁被登录页打断。

然后浏览器打开 `https://todo.example.com`，完成邮箱验证码登录后应该能看到应用。

**日历订阅要绕过 Access**：日历应用没法完成邮箱验证码登录，Google 日历还是从它自己的服务器来拉。在同一个 Application 里再加一条策略，或者新建一个 Application：

- 路径填 `todo.example.com/ics/`。
- 策略：Action 选 **Bypass**，Include → Everyone。

链接里的 token 是唯一的防护，泄露了就在设置页「重新生成链接」。验证：`curl -I https://todo.example.com/ics/<token>.ics` 应该返回 200 和 `text/calendar`，而不是跳转到登录页。

**电子工牌用 service token**（用工牌时才需要，ARCHITECTURE.md §8.10）：工牌也没法完成邮箱登录。

- Zero Trust → Access → Service Auth → 新建一个 service token，记下 Client ID 和 Client Secret，写进工牌的配置。
- 新建一个 Application，路径填 `todo.example.com/api/v1/badge/`，策略 Action 选 **Service Auth**，Include → Service Token → 刚才那个。
- 验证：`curl -H "CF-Access-Client-Id: <id>" -H "CF-Access-Client-Secret: <secret>" https://todo.example.com/api/v1/badge/snapshot` 应该返回 JSON。

## 6. Bark 提醒

在应用的「设置」里填 Bark 地址（`https://api.day.app/<你的 key>`），保存后点「测试」，iPhone 应该能收到一条推送。

## 7. Agent（Codex 登录）

Codex 程序随后端依赖安装，不需要另外安装 Codex CLI。`pd-runner` 自己启动 Codex 进程，负责排队和写回结果。agent 只读：完善任务、维护总览和写周报，不改待办，也不写文件（ARCHITECTURE.md §9）。

1. 打开应用的「设置 → Agent」，确认 runner 显示「在线」。
2. 第一次使用时 Codex 状态是「未登录」，点「登录 Codex」，页面会显示一个验证链接和验证码。
3. 在任意能访问 OpenAI 的设备上打开链接、输入验证码，用你的 ChatGPT 账号完成授权。
4. 页面显示「已登录」后，就可以在任务详情里点「让 Agent 完善」（✨ 按钮）了。

登录凭据保存在 `PD_CODEX_HOME`（默认 `/srv/pd/data/codex`）。**不要从其他机器复制 `auth.json` 过来，也不要从备份恢复这个目录**：refresh token 只能用一次，两边共用会互相作废（见 ARCHITECTURE.md §9.8）。同样的原因，服务器上只能有 `pd-runner` 这一个 Codex 进程。以后如果掉线，runner 会通过 Bark 提醒你，回到设置页重新登录即可。

如果服务器配置了 HTTP 代理，runner 已经为 `127.0.0.1` 设置了 `NO_PROXY`，本机的 MCP 请求不会走代理。

第一次完善前确认沙箱可用：`journalctl -u pd-runner` 里不应该有 Codex 关于 sandbox / bubblewrap 的警告。只读沙箱同样依赖 bubblewrap，如果运行一开始就报权限错误，回到第 2 节检查 `bwrap`，另见 ARCHITECTURE.md §9.7。

## 8. 备份（→ R2）

数据库用 litestream 实时复制，云盘和 agent 的家用 restic 每天备份一次，都放在同一个 R2 bucket 里。

先在 Cloudflare R2 建一个 bucket（比如 `pd-backup`），再建一个对这个 bucket 有读写权限的 API token，记下 Access Key ID 和 Secret。

### 数据库（litestream）

1. 准备好上面的 bucket 和 token。
2. 从 [litestream releases](https://github.com/benbjohnson/litestream/releases) 下载 `.deb` 安装。
3. 配置：

   ```sh
   sudo cp /srv/pd/deploy/litestream.example.yml /etc/litestream.yml
   sudo nano /etc/litestream.yml     # 填 bucket 和 <account-id>

   sudo systemctl edit litestream    # 在打开的文件里写入下面三行
   # [Service]
   # Environment=LITESTREAM_ACCESS_KEY_ID=...
   # Environment=LITESTREAM_SECRET_ACCESS_KEY=...

   sudo systemctl enable --now litestream
   journalctl -u litestream -n 20    # 确认开始复制
   ```

   litestream 以 root 运行，需要能读写 `/srv/pd/data/`。

**恢复**：先 `sudo systemctl stop pd-app`，把现有的 `app.db*` 移走，然后执行 `sudo litestream restore /srv/pd/data/app.db`，把文件属主改回 `pd`，再启动服务。

### 云盘和 agent 的家（restic）

```sh
sudo cp /srv/pd/deploy/backup/restic.env.example /etc/pd/restic.env
sudo chown root:pd /etc/pd/restic.env && sudo chmod 640 /etc/pd/restic.env
sudo nano /etc/pd/restic.env        # 填仓库地址、密码和 R2 的 key

sudo cp /srv/pd/deploy/systemd/pd-backup.service /srv/pd/deploy/systemd/pd-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start pd-backup      # 先手动跑一次，第一次会初始化仓库
journalctl -u pd-backup -n 20
sudo systemctl enable --now pd-backup.timer
```

- 每天凌晨 4 点（服务器时区）左右备份 `data/drive/` 和 `data/agent/`，保留 7 天、4 周、6 个月的快照。
- **`RESTIC_PASSWORD` 另外存一份**，丢了备份就打不开了。
- 查看快照：`sudo -u pd bash -c 'set -a; . /etc/pd/restic.env; restic snapshots'`。
- 恢复到临时目录再挑着拷回去：同样加载环境变量后执行 `restic restore latest --target /tmp/restore`。

## 日常发布

本机 `git push` 之后，在 VPS 上执行：

```sh
sudo -iu pd /srv/pd/deploy/deploy.sh
```

### 停用 pd-codex

只针对跑过 M5 版本（有 `pd-codex` 服务、桌面版接力）的服务器，升级时做一次，**在运行 `deploy.sh` 之前**。现在 runner 自己启动 Codex，`pd-codex` 再跑着的话，两个进程共用一份登录会互相作废（ARCHITECTURE.md §9.8），所以新的 `deploy.sh` 在 `git pull` 之后发现它还在运行会直接退出。

先手动拉代码：下面要用到新的 `pd-runner.service` 和 AGENTS.md，而磁盘上旧版的 `deploy.sh` 还会去重启 `pd-codex`，不要用它来拉。

```sh
# 1. 拉新代码，先不重启任何服务
sudo -iu pd git -C /srv/pd pull --ff-only

# 2. 停用并删除 pd-codex，换上不再依赖它的 pd-runner.service
sudo systemctl disable --now pd-codex
sudo rm /etc/systemd/system/pd-codex.service
sudo cp /srv/pd/deploy/systemd/pd-runner.service /etc/systemd/system/
sudo systemctl daemon-reload

# 3. app.env 去掉 PD_CODEX_DAEMON；sudoers 去掉重启 pd-codex 的那一行
sudo sed -i '/^PD_CODEX_DAEMON=/d' /etc/pd/app.env
echo 'pd ALL=(root) NOPASSWD: /usr/bin/systemctl restart pd-app pd-runner' | sudo tee /etc/sudoers.d/pd-deploy

# 4. 换上只读版的 agent 守则（runner 只补缺少的文件，不会覆盖已有的）
sudo -u pd cp /srv/pd/deploy/agent-home/AGENTS.md /srv/pd/data/agent/AGENTS.md

# 5. 照常部署：迁移、构建、重启 pd-app 和 pd-runner
sudo -iu pd /srv/pd/deploy/deploy.sh
```

- 第 2 步之后、第 5 步之前，旧的 runner 连不上 Codex，运行会失败；部署完在界面上重试即可。迁移会取消还在排队或运行的「交给 Agent」和定时运行。
- 第 4 步：`data/agent/AGENTS.md` 自己改过的话，不要直接覆盖，对照新版手动合并（新版去掉了 `memory/`、`tools/`、接力与交付，改成只读）。
- 任务目录里的 `HANDOFF.md`、`NOTES.md` 和产出文件会留着，在云盘的「Agent」根目录能看到。

桌面版接力用的访问也可以一并清掉（可选）：

```sh
# 服务器上
sudo rm /home/pd/.codex          # 指向 data/codex 的符号链接
sudo rm /usr/local/bin/codex     # 指向 venv 里 codex 的符号链接
sudo -u pd sed -i '/pd-codex desktop/d' /home/pd/.ssh/authorized_keys
```

Mac 上：删掉 `~/.ssh/config` 里的 `Host pd` 一段和 `~/.ssh/pd_codex`、`~/.ssh/pd_codex.pub`，ChatGPT 桌面版「设置 → Connections」里移除这台主机。

## 排障

| 现象 | 排查 |
|---|---|
| 部署脚本最后报 app did not come up | `journalctl -u pd-app -n 50` |
| 浏览器显示 502 / 1033 | `curl 127.0.0.1:8000` 能不能通；cloudflared 的主机名是否指向 `127.0.0.1:8000` |
| 页面能打开但接口失败，控制台报 CORS | Access 会话过期，刷新页面重新登录 |
| 收不到提醒 | 设置页「测试」能否收到；`journalctl -u pd-app` 里有没有 `Bark reminder failed` |
| 设置页显示 runner 离线 | `journalctl -u pd-runner -n 50` |
| 部署脚本报 pd-codex is still running | 按上面「停用 pd-codex」做一遍 |
| 让 Agent 完善后一直排队 | runner 是否在线、Codex 是否已登录（设置 → Agent） |
