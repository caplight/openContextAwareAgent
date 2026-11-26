#!/usr/bin/env bash
# 启动 demo：新 UI（React+Vite 前端 + FastAPI 后端，单端口 8000）
#
# 架构：FastAPI (enterprise_kb.api) 托管 web/dist（SPA）+ SSE 流式聊天 + 评估闭环 API
#   - 前端已由 Streamlit 迁移到 React+Vite+Tailwind（见 docs/spec-ui.md v1.0）
#   - 旧 Streamlit 前端（frontend/streamlit_app.py）已废弃，不再启动
#
# ⚠️ 关键：必须去掉 ALL_PROXY/all_proxy（socks 代理会让 litellm/httpx 报
#    "Unknown scheme for proxy URL"），保留 http 代理（deepseek/brave 需要走它）。
#
# ⚠️ hgfs（VMware 共享文件夹）不支持 symlink，web/node_modules/.bin 软链接缺失，
#    无法用 `npm run build`，需用 node 直接调 tsc / vite 二进制。
#
# 用法：bash scripts/start_demo.sh [--rebuild]
#   --rebuild  强制重新 build 前端（默认：web/dist 存在则跳过 build）
set -euo pipefail

cd "$(dirname "$0")/.."   # 切到 demo 项目根目录

REBUILD=0
if [ "${1:-}" = "--rebuild" ]; then
  REBUILD=1
fi

# ---------- 1. 加载 .env 里的 key 到环境变量 ----------
# ⚠️ litellm 的 deepseek provider 只读 DEEPSEEK_API_KEY 环境变量，不读属性/字段。
if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

# ---------- 2. build 前端（web/dist） ----------
if [ "$REBUILD" = "1" ] || [ ! -f web/dist/index.html ]; then
  echo "=== build 前端（tsc + vite）==="
  (
    cd web
    node node_modules/typescript/bin/tsc -b
    node node_modules/vite/bin/vite.js build
  )
else
  echo "=== web/dist 已存在，跳过 build（加 --rebuild 强制重建）==="
fi

# ---------- 3. 停掉旧进程（8000 FastAPI + 8501 旧 Streamlit） ----------
for PORT in 8000 8501; do
  OLD_PID=$(ss -tlnp 2>/dev/null | grep ":$PORT " | grep -oP 'pid=\K[0-9]+' | head -1 || true)
  if [ -n "$OLD_PID" ]; then
    echo "停掉旧 $PORT 进程 (PID=$OLD_PID)"
    kill -9 "$OLD_PID" 2>/dev/null || true
  fi
done
sleep 2

# ---------- 4. 启动 FastAPI（去掉 socks 代理，保留 http 代理） ----------
env -u ALL_PROXY -u all_proxy PYTHONPATH=src \
  nohup /data/venvs/enterprise-kb/bin/uvicorn enterprise_kb.api:app \
    --host 0.0.0.0 --port 8000 \
    > /tmp/fastapi_8000.log 2>&1 &

echo "新 PID=$!"
# 等待启动（uvicorn + agent 构建约 10s），带重试健康检查（最多 30s）
for i in $(seq 1 15); do
  sleep 2
  CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/ 2>/dev/null || echo "000")
  if [ "$CODE" = "200" ]; then
    echo "首页健康检查 HTTP $CODE（第 $i 次，约 $((i * 2))s）"
    break
  fi
  [ "$i" = "15" ] && echo "首页健康检查 HTTP $CODE（30s 仍未就绪）"
done
