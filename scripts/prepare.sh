#!/usr/bin/env bash
# 读取任务、下载 APK、确定要做哪些事
set -euo pipefail

TASK_ID="${TASK_ID:-}"
MODE="${MODE:-auto}"
mkdir -p work/out

if [[ ! "$TASK_ID" =~ ^[a-z0-9][a-z0-9-]{2,39}$ ]]; then
  echo "task_id 只能用 3-40 位小写字母/数字/横线: $TASK_ID"
  exit 1
fi

TASK_JSON="jobs/${TASK_ID}/task.json"
if [ ! -s "$TASK_JSON" ]; then
  echo "没有找到 jobs/${TASK_ID}/task.json，用默认任务"
  mkdir -p "jobs/${TASK_ID}"
  echo '{}' > "$TASK_JSON"
fi

# 用 python 从 task.json 里读字段
read_json() {
  python3 - "$TASK_JSON" "$1" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
v = d.get(sys.argv[2], "")
if isinstance(v, bool):
    print("true" if v else "false")
elif v is None:
    print("")
else:
    print(v)
PY
}

T_MODE="$(read_json mode)"
T_APK_URL="$(read_json apk_url)"
T_PKG="$(read_json package)"
T_SCRIPT_URL="$(read_json script_url)"
T_INJECT="$(read_json inject)"
T_DURATION="$(read_json duration)"
T_LAUNCH="$(read_json launch)"

[ "$MODE" = "auto" ] && MODE="${T_MODE:-static}"

if [ -z "$T_PKG" ]; then
  PACKAGE_FROM_FILE="$(read_json package)"
  T_PKG="$PACKAGE_FROM_FILE"
fi

echo "TASK_ID=$TASK_ID MODE=$MODE"

# ---- 下载 APK ----
APK_OK=false
if [ "$MODE" != "probe" ]; then
  # 1) 仓库里直接放的 jobs/<id>/apk
  if [ -s "jobs/${TASK_ID}/apk" ]; then
    cp "jobs/${TASK_ID}/apk" work/app.apk
    APK_OK=true
    echo "APK 来自仓库文件"
  elif [ -n "$T_APK_URL" ]; then
    echo "下载 APK: $T_APK_URL"
    curl -fL --retry 3 --max-time 600 -o work/app.apk "$T_APK_URL" || true
    if [ -s work/app.apk ]; then APK_OK=true; else echo "APK 下载失败"; fi
  elif [ -s "jobs/${TASK_ID}/apk_url.txt" ]; then
    URL="$(cat "jobs/${TASK_ID}/apk_url.txt")"
    curl -fL --retry 3 --max-time 600 -o work/app.apk "$URL" || true
    if [ -s work/app.apk ]; then APK_OK=true; fi
  fi

  if [ "$APK_OK" != "true" ]; then
    echo "没有可用的 APK（需要 jobs/<id>/apk 或 apk_url）"
    exit 2
  fi
  # 文件头像 zip 吗
  if ! python3 -c "import sys; d=open('work/app.apk','rb').read(2); sys.exit(0 if d==b'PK' else 1)"; then
    echo "下载到的不是 ZIP/APK 文件（文件头不对）"
    exit 2
  fi
  ls -lh work/app.apk
fi

# ---- 包名 ----
if [ -z "$T_PKG" ] && [ "$APK_OK" = "true" ]; then
  T_PKG="$(aapt2 dump badging work/app.apk 2>/dev/null | sed -n "s/^package: name='\([^']*\)'.*/\1/p" | head -1 || true)"
fi

# ---- 脚本 ----
if [ -n "$T_SCRIPT_URL" ]; then
  curl -fL --retry 3 --max-time 120 -o work/script.js "$T_SCRIPT_URL" || true
elif [ -s "jobs/${TASK_ID}/script.js" ]; then
  cp "jobs/${TASK_ID}/script.js" work/script.js
fi

# ---- 决定各阶段 ----
DO_STATIC=false
DO_INJECT=false
RUN_DYNAMIC=false

case "$MODE" in
  probe) RUN_DYNAMIC=true ;;
  static) DO_STATIC=true ;;
  inject) DO_STATIC=true; DO_INJECT=true ;;
  run) DO_STATIC=true; RUN_DYNAMIC=true; if [ "$T_INJECT" = "true" ]; then DO_INJECT=true; fi ;;
  *) echo "未知 mode: $MODE"; exit 1 ;;
esac

{ echo "mode=$MODE"; echo "package=$T_PKG"; echo "do_static=$DO_STATIC"; echo "do_inject=$DO_INJECT"; echo "run_dynamic=$RUN_DYNAMIC"; } >> "$GITHUB_OUTPUT"

# 存一份给后续脚本用
{
  echo "TASK_ID=$TASK_ID"
  echo "MODE=$MODE"
  echo "PACKAGE=$T_PKG"
  echo "DURATION=${T_DURATION:-25}"
  echo "LAUNCH=${T_LAUNCH:-true}"
} > work/plan.env

echo "计划: static=$DO_STATIC inject=$DO_INJECT dynamic=$RUN_DYNAMIC package=$T_PKG"
