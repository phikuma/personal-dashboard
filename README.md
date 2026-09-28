# Personal Dashboard

自用的「带事项管理的 Codex」：嘀嗒清单式的待办、云盘、由 Codex 驱动的 agent。设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 本地开发

后端（`backend/`，Python 3.12 + uv）：

```sh
cd backend
uv run alembic upgrade head
uv run fastapi dev app/main.py        # http://127.0.0.1:8000，接口文档在 /docs
uv run pytest && uv run ruff check .
```

前端（`frontend/`，Vite + React + shadcn/ui）：

```sh
cd frontend
npm install
npm run dev                            # http://localhost:5173，/api 代理到后端
npm run gen:api                        # 后端接口改动后重新生成 TS 类型
npm run build
```

数据默认放在仓库根目录的 `data/`（已被 git 忽略），可用 `PD_DATA_DIR` 改位置。其余配置见 [backend/README.md](backend/README.md)。
