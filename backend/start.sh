#!/usr/bin/env bash
# AI 改写助手 一键启动脚本（macOS / Linux）
# 首次运行自动：创建虚拟环境 → 装依赖 → 生成 .env → 启动服务并打开浏览器
set -e
cd "$(dirname "$0")"

PORT="${PORT:-8300}"
PY=python3

# 1. 检查 Python
if ! command -v $PY >/dev/null 2>&1; then
  echo "❌ 未找到 python3，请先安装 Python 3.11+（https://www.python.org/downloads/）"
  exit 1
fi

# 2. 虚拟环境
if [ ! -d .venv ]; then
  echo "📦 首次运行：创建虚拟环境..."
  $PY -m venv .venv || { echo "❌ venv 创建失败"; exit 1; }
fi

# 3. 依赖
if [ ! -f .venv/bin/fastapi ]; then
  echo "📦 安装依赖（约 1-2 分钟）..."
  if [ -f .venv/bin/pip ]; then
    .venv/bin/pip install -q -r requirements.txt
  else
    VIRTUAL_ENV="$PWD/.venv" uv pip install -q -r requirements.txt 2>/dev/null \
      || { .venv/bin/python -m ensurepip --upgrade >/dev/null 2>&1 && .venv/bin/python -m pip install -q -r requirements.txt; } \
      || { echo "❌ 依赖安装失败，请手动执行: .venv/bin/pip install -r requirements.txt"; exit 1; }
  fi
fi

# 4. .env
if [ ! -f .env ]; then
  echo "⚙️  生成默认配置 .env（本地模式，无需微信）..."
  cp .env.example .env
fi

# 5. 提示模型 Key
if ! grep -qE "^(ZHIPU_API_KEY|DEEPSEEK_API_KEY|VOLC_API_KEY)=\S+" .env; then
  echo ""
  echo "⚠️  尚未配置模型 API Key，改写功能不可用。"
  echo "    编辑 backend/.env，任选其一填入："
  echo "      ZHIPU_API_KEY=...     智谱（GLM-4.7-Flash 免费）: https://open.bigmodel.cn"
  echo "      DEEPSEEK_API_KEY=...  DeepSeek（约 0.3 分/次）: https://platform.deepseek.com"
  echo ""
fi

echo "🚀 启动服务: http://127.0.0.1:$PORT/web/"
(sleep 3 && open "http://127.0.0.1:$PORT/web/" 2>/dev/null || xdg-open "http://127.0.0.1:$PORT/web/" 2>/dev/null) &
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
