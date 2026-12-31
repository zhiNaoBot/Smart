#!/usr/bin/env bash
# 在已经起来的 AVD 里跑：推 frida-server -> 装 APK -> 跑 hook 脚本
set -uo pipefail
mkdir -p work/out
[ -f work/plan.env ] && . work/plan.env
TASK_ID="${TASK_ID:-task}"
PACKAGE="${PACKAGE:-${PKG:-}}"
DURATION="${DURATION:-25}"
LAUNCH="${LAUNCH:-true}"

log() { echo "[dynamic] $*"; }

log "等待设备..."
adb wait-for-device
adb shell 'while [ "$(getprop sys.boot_completed)" != "1" ]; do sleep 2; done' || true

log "尝试 adb root..."
adb root || true
sleep 3
adb shell id || true
adb shell getprop ro.product.cpu.abi || true

# ---------- frida-server ----------
FV="$(curl -s --max-time 30 https://api.github.com/repos/frida/frida/releases/latest | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1)"
[ -z "$FV" ] && FV="16.5.9"
log "frida $FV"
curl -fL --retry 3 --max-time 300 -o work/frida-server.xz \
  "https://github.com/frida/frida/releases/download/${FV}/frida-server-${FV}-android-x86_64.xz"
xz -dc work/frida-server.xz > work/frida-server
adb push work/frida-server /data/local/tmp/frida-server >/dev/null
adb shell chmod 755 /data/local/tmp/frida-server
adb shell "pkill -f frida-server 2>/dev/null; /data/local/tmp/frida-server >/dev/null 2>&1 &" || true
sleep 4
adb shell "ps -A | grep frida" || true

pip install --quiet --break-system-packages frida frida-tools || true
frida-version-check() { frida --version || true; }
log "frida client: $(frida --version 2>/dev/null || echo none)"

# ---------- 装 APK ----------
INSTALLED=false
if [ -s work/out/app.apk ]; then
  log "安装 APK..."
  adb install -r -g work/out/app.apk || adb install -r work/out/app.apk || true
  if adb shell pm list packages | grep -q "${PACKAGE}"; then INSTALLED=true; fi
  log "installed=$INSTALLED package=$PACKAGE"
fi

# ---------- 跑 frida ----------
RESULT_JS="work/script.js"
if [ ! -s "$RESULT_JS" ]; then
  cat > "$RESULT_JS" <<'JS'
Java.perform(function () {
  console.log("[probe] Java bridge OK");
  var classes = Java.enumerateLoadedClassesSync();
  console.log("[probe] loaded classes: " + classes.length);
  console.log("[probe] sample: " + classes.slice(0, 20).join(","));
});
JS
fi

FRIDA_OK=false
FRIDA_OUT="work/out/frida.log"
: > "$FRIDA_OUT"

if [ "$INSTALLED" = "true" ] && [ "$LAUNCH" = "true" ]; then
  log "spawn + hook: $PACKAGE"
  timeout $((DURATION + 25)) python3 scripts/run_frida.py "$PACKAGE" "$RESULT_JS" "$DURATION" > "$FRIDA_OUT" 2>&1 || true
  if [ ! -s "$FRIDA_OUT" ]; then
    log "python 方式无输出，回落 CLI"
    timeout "$DURATION" frida -U -f "$PACKAGE" -l "$RESULT_JS" -q -o "$FRIDA_OUT" 2>&1 || true
  fi
  FRIDA_OK=true
else
  log "无包可装，跑 frida-ps 验证环境"
  frida-ps -U > work/out/frida-ps.txt 2>&1 || true
  frida -U -l "$RESULT_JS" -o "$FRIDA_OUT" -q -n "gadget" 2>/dev/null || true
  if [ -s work/out/frida-ps.txt ]; then FRIDA_OK=true; fi
fi

# logcat
adb logcat -d -t 400 > work/out/logcat.txt 2>/dev/null || true

# ---------- 汇总 ----------
python3 - "$TASK_ID" "$PACKAGE" "$INSTALLED" "$FRIDA_OK" <<'PY'
import json, os, sys
task_id, pkg, installed, frida_ok = sys.argv[1:5]
d = {"task_id": task_id, "package": pkg,
     "installed": installed == "true",
     "frida_ran": frida_ok == "true", "frida_log": "", "frida_ps": ""}
for f, k in (("work/out/frida.log", "frida_log"), ("work/out/frida-ps.txt", "frida_ps")):
    if os.path.exists(f):
        d[k] = open(f, encoding="utf-8", errors="ignore").read()[:20000]
json.dump(d, open("work/out/dynamic.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(json.dumps({k: (v[:200] if isinstance(v, str) else v) for k, v in d.items()}, ensure_ascii=False)[:800])
PY

log "完成"
