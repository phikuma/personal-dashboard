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
# node（系统级，用 root 或 sudo）
curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
sudo apt install -y nodejs

# uv（装在 pd 用户下）
sudo -iu pd
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## 3. 配置和 systemd 服务

```sh
sudo mkdir -p /etc/pd
sudo cp /srv/pd/deploy/app.env.example /etc/pd/app.env
sudo chown root:pd /etc/pd/app.env && sudo chmod 640 /etc/pd/app.env
sudo nano /etc/pd/app.env           # 填 PD_PUBLIC_BASE_URL；PD_CODEX_HOME 保持默认即可

sudo cp /srv/pd/deploy/systemd/pd-app.service /srv/pd/deploy/systemd/pd-runner.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable pd-app pd-runner

# 允许 pd 用户在部署脚本里重启服务
echo 'pd ALL=(root) NOPASSWD: /usr/bin/systemctl restart pd-app pd-runner' | sudo tee /etc/sudoers.d/pd-deploy
sudo chmod 440 /etc/sudoers.d/pd-deploy
```

## 4. 第一次部署

```sh
sudo -iu pd /srv/pd/deploy/deploy.sh
```

脚本会依次拉代码、装后端依赖、跑数据库迁移、构建前端、重启服务，最后检查服务是否起来。看到 `==> up: ...` 就说明成功了。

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

以后做日历订阅（ICS）时，还要给 `/ics/*` 加一条 Bypass 策略，见 ARCHITECTURE.md §8.5。

## 6. Bark 提醒

在应用的「设置」里填 Bark 地址（`https://api.day.app/<你的 key>`），保存后点「测试」，iPhone 应该能收到一条推送。

## 7. Agent（Codex 登录）

agent 由 `pd-runner` 服务驱动，它自带 Codex 程序，不需要另外安装 Codex CLI。

1. 打开应用的「设置 → Agent」，确认 runner 显示「在线」。
2. 第一次使用时 Codex 状态是「未登录」，点「登录 Codex」，页面会显示一个验证链接和验证码。
3. 在任意能访问 OpenAI 的设备上打开链接、输入验证码，用你的 ChatGPT 账号完成授权。
4. 页面显示「已登录」后，就可以在任务详情里点「派给 Agent」了。

登录凭据保存在 `PD_CODEX_HOME`（默认 `/srv/pd/data/codex`）。**不要从其他机器复制 `auth.json` 过来，也不要从备份恢复这个目录**：refresh token 只能用一次，两边共用会互相作废（见 ARCHITECTURE.md §9.8）。以后如果掉线，runner 会通过 Bark 提醒你，回到设置页重新登录即可。

如果服务器配置了 HTTP 代理，runner 已经为 `127.0.0.1` 设置了 `NO_PROXY`，本机的 MCP 请求不会走代理。

## 8. 备份（litestream → R2）

1. 在 Cloudflare R2 建一个 bucket（比如 `pd-backup`），再建一个对这个 bucket 有读写权限的 API token，记下 Access Key ID 和 Secret。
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

## 日常发布

本机 `git push` 之后，在 VPS 上执行：

```sh
sudo -iu pd /srv/pd/deploy/deploy.sh
```

## 排障

| 现象 | 排查 |
|---|---|
| 部署脚本最后报 app did not come up | `journalctl -u pd-app -n 50` |
| 浏览器显示 502 / 1033 | `curl 127.0.0.1:8000` 能不能通；cloudflared 的主机名是否指向 `127.0.0.1:8000` |
| 页面能打开但接口失败，控制台报 CORS | Access 会话过期，刷新页面重新登录 |
| 收不到提醒 | 设置页「测试」能否收到；`journalctl -u pd-app` 里有没有 `Bark reminder failed` |
| 设置页显示 runner 离线 | `journalctl -u pd-runner -n 50` |
| 派给 Agent 后一直排队 | runner 是否在线、Codex 是否已登录（设置 → Agent） |
