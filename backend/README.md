# AI 改写助手

粘贴文章链接（或热榜话题）→ AI 深度改写 + 生成爆款标题 → 一键复制去发布。支持今日头条 / 公众号 / 小红书三种风格。

**本地自用版**：跑在自己电脑上，接入自己的模型 API Key，不扣次数、无需微信、数据不出本机。

## 快速开始（3 步）

```bash
# 1. 进入 backend 目录
cd backend

# 2. 一键启动（自动装依赖 + 配置 + 起服务 + 开浏览器）
bash start.sh        # macOS / Linux
# Windows: 双击 start.bat

# 3. 浏览器自动打开 http://127.0.0.1:8300/web/
```

首次启动前，把你的模型 API Key 填进 `backend/.env`（没有 Key 也能启动，只是改写功能不可用）：

```ini
DEEPSEEK_API_KEY=sk-xxxx    # DeepSeek，约 0.3 分/次，https://platform.deepseek.com
# 或
ZHIPU_API_KEY=xxx.yyy       # 智谱 GLM-4.7-Flash 免费，https://open.bigmodel.cn
```

两个都填则自动组成降级链（首选失败自动切换）。

## 功能

- **改写**：粘贴链接自动抓文（头条 m 站 / 公众号 / 通用网页），或手动粘贴标题全文；头条/公众号/小红书三种风格；轻度润色 / 深度重构两档深度；1/3/5 个爆款标题候选 + 换一批
- **热榜**：每 12 分钟自动拉取今日头条官方热搜（50 条），LLM 自动按领域打标（财经/科技/体育…），点词条可一键作为改写素材
- **原创度提示**：改写结果与原文相似度 >60% 自动警示
- **合规内建**：结果页标注「AI 生成」、素材与结果 7 天自动清理、内容安全检查（本地模式默认跳过）
- **模型网关**：多厂商降级链、429 限流自动重试、单模型 3 连败自动摘除、日预算控制，模型切换全程不改代码

## 配置说明（backend/.env）

| 配置 | 默认 | 说明 |
|------|------|------|
| `ZHIPU_API_KEY` / `DEEPSEEK_API_KEY` / `VOLC_API_KEY` | 空 | 模型 Key，任填其一即可工作 |
| `MODEL_DEV_FREE_MODE` | `1` | standard 档优先走 GLM 免费模型（有 zhipu Key 时省钱） |
| `LOCAL_UNLIMITED` | `1` | 本地自用：不扣次数。**商业化部署必须设 0** |
| `WX_MOCK` / `WXPAY_MOCK` / `MSGSECCHECK_MOCK` | `1` | 微信登录 / 支付 / 内容安全全部 mock（本地无需微信） |
| `FETCH_GLOBAL_CONCURRENCY` | `5` | 抓取并发上限 |
| `MATERIAL_RETENTION_DAYS` | `7` | 素材保留天数，到期自动清理 |

## 常见问题

**改写报「暂无可用模型」**：`.env` 里没填模型 Key，或 Key 无效。跑 `tail -f backend/uvicorn.log` 看具体报错。

**头条/公众号链接抓不到**：平台反爬随时可能收紧。产品兜底是手动粘贴——点「没有链接？手动粘贴标题和全文」永远可用。

**想给家人朋友用**：局域网内把启动命令换成 `uvicorn app.main:app --host 0.0.0.0 --port 8300`，别人访问 `http://你的IP:8300/web/`。注意模型 Key 费用是共享的，可设 `LOCAL_UNLIMITED=0` 恢复按次扣费。

**想做商业化部署**（多用户、真扣费、微信登录）：参考项目根目录 `产品蓝图.md` 的合规清单——需要已备案域名 + HTTPS、企业主体、深度合成类目等。代码已内置生产防呆：`APP_ENV=prod` 时强制要求真实密钥与合规配置，缺一拒绝启动。

## 技术栈

FastAPI + SQLAlchemy + SQLite（零配置，数据在 `backend/data/app.db`）+ APScheduler + trafilatura/GNE 抓取 + 原生 H5 单页（无构建步骤）。生产可切 MySQL（改 `DATABASE_URL`）。

## 目录结构

```
backend/
├── app/
│   ├── main.py            # 应用入口（路由注册/定时任务/启动校验）
│   ├── config.py          # 全部配置项
│   ├── llm.py             # 模型网关（降级链/重试/成本控制）
│   ├── prompts.py         # 三风格 × 两深度提示词
│   ├── rewrite_service.py # 改写编排（扣费/审核/相似度/返还）
│   ├── scraper/           # 头条/公众号/通用三 Adapter
│   ├── hotboard_service.py# 热榜拉取+LLM 打标
│   ├── security.py        # msgSecCheck 内容安全
│   ├── static/web/        # H5 前端（单文件，无构建）
│   └── routers/           # 7 组 API 路由
├── data/app.db            # SQLite（运行时生成）
├── start.sh / start.bat   # 一键启动
└── .env                   # 你的密钥（不会上传 git）
```
