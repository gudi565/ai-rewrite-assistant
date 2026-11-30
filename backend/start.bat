@echo off
REM AI 改写助手 一键启动脚本（Windows）
chcp 65001 >nul
cd /d "%~dp0"

set PORT=8300

REM 1. 检查 Python
where python >nul 2>nul
if errorlevel 1 (
  echo ❌ 未找到 python，请先安装 Python 3.11+ https://www.python.org/downloads/
  pause
  exit /b 1
)

REM 2. 虚拟环境
if not exist .venv (
  echo 📦 首次运行：创建虚拟环境...
  python -m venv .venv
)

REM 3. 依赖
if not exist .venv\Scripts\uvicorn.exe (
  echo 📦 安装依赖（约 1-2 分钟）...
  .venv\Scripts\python -m pip install -q -r requirements.txt
)

REM 4. .env
if not exist .env (
  echo ⚙️ 生成默认配置 .env（本地模式，无需微信）...
  copy .env.example .env >nul
)

echo.
echo 🚀 启动服务: http://127.0.0.1:%PORT%/web/
start "" "http://127.0.0.1:%PORT%/web/"
.venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
