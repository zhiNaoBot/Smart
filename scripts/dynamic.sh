#!/usr/bin/env bash
# 在已经起来的 AVD 里跑：推 frida-server -> 装 APK -> 跑 hook 脚本
set -uo pipefail
mkdir -p work/out
[ -f work/plan.env ] && . work/plan.env
TASK_ID="${TASK_ID:-task}"
PACKAGE="${PACKAGE:-${PKG:-}}"
DURATION="${DURATION:-25}"
LAUNCH="${LAUNCH:-true}"

# dynamic job 没有 analyze 阶段的 plan.env，从任务文件补齐 duration / launch
if [ -s "jobs/${TASK_ID}/task.json" ]; then
  eval "$(python3 - "$TASK_ID" <<'PY'
import json, shlex, sys
try:
    d = json.load(open(f"jobs/{sys.argv[1]}/task.json"))
except Exception:
    d = {}
if d.get("duration"): print("DURATION=" + shlex.quote(str(d["duration"])))
if "launch" in d: print("LAUNCH=" + ("true" if d["launch"] else "false"))
PY
)"
fi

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
pip install --quiet --break-system-packages frida frida-tools || true
FV="$(python3 -c 'import frida;print(frida.__version__)' 2>/dev/null || true)"
[ -z "$FV" ] && FV="17.32.3"
log "frida $FV"
if [ ! -s work/frida-server ] || [ "$(cat work/frida-server.ver 2>/dev/null || true)" != "$FV" ]; then
  curl -fL --retry 3 --max-time 300 -o work/frida-server.xz \
    "https://github.com/frida/frida/releases/download/${FV}/frida-server-${FV}-android-x86_64.xz"
  xz -dc work/frida-server.xz > work/frida-server
  echo "$FV" > work/frida-server.ver
fi
adb push work/frida-server /data/local/tmp/frida-server >/dev/null
adb shell chmod 755 /data/local/tmp/frida-server
adb shell "ls -l /data/local/tmp/frida-server" || true

# 注意：不能用 pkill -f——整条命令行里带 frida-server 的 shell 自己也会被匹配，后面的启动命令直接被截断
adb shell "pkill -x frida-server >/dev/null 2>&1; true" || true
sleep 1
adb shell "nohup /data/local/tmp/frida-server > /data/local/tmp/frida-server.log 2>&1 < /dev/null &" || true

SERVER_UP=false
for i in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  if adb shell "ps -A | grep -q '[f]rida-server'"; then SERVER_UP=true; break; fi
done
if [ "$SERVER_UP" != "true" ]; then
  log "nohup 方式没存活，换宿主机后台方式"
  (adb shell /data/local/tmp/frida-server > work/frida-server.log 2>&1 &)
  sleep 6
  if adb shell "ps -A | grep -q '[f]rida-server'"; then SERVER_UP=true; fi
fi
log "frida-server alive=$SERVER_UP"
adb shell "ps -A | grep frida" || true
adb shell "tail -n 20 /data/local/tmp/frida-server.log 2>/dev/null" || true

log "frida client: $(frida --version 2>/dev/null || echo none)"
for i in 1 2 3 4 5 6 7 8; do
  if timeout 25 frida-ps -U > work/out/frida-ps.txt 2>&1 && [ -s work/out/frida-ps.txt ]; then break; fi
  sleep 3
done
log "frida-ps head: $(head -3 work/out/frida-ps.txt 2>/dev/null | tr '\n' ' ')"

# ---------- 装 APK ----------
INSTALLED=false
if [ -s work/out/app.apk ]; then
  log "安装 APK..."
  adb install -r -g work/out/app.apk || adb install -r work/out/app.apk || true
  if adb shell pm list packages | grep -q "${PACKAGE}"; then INSTALLED=true; fi
  log "installed=$INSTALLED package=$PACKAGE"
fi

# ---------- 授权（悬浮窗 / 存储），通用 ----------
if [ -n "${PACKAGE}" ]; then
  adb shell "appops set ${PACKAGE} SYSTEM_ALERT_WINDOW allow" >/dev/null 2>&1 || true
  adb shell "appops set ${PACKAGE} MANAGE_EXTERNAL_STORAGE allow" >/dev/null 2>&1 || true
  adb shell "pm grant ${PACKAGE} android.permission.WRITE_EXTERNAL_STORAGE" >/dev/null 2>&1 || true
  adb shell "pm grant ${PACKAGE} android.permission.READ_EXTERNAL_STORAGE" >/dev/null 2>&1 || true
fi
# 后台定时截屏（frida 跑的同时）
( for i in 1 2 3 4 5 6 7 8; do sleep 8; adb exec-out screencap -p > "work/out/screen${i}.png" 2>/dev/null; done ) &
SHOT_PID=$!

# ---------- 跑 frida ----------
RESULT_JS="work/script.js"
if [ ! -s "$RESULT_JS" ] && [ -s "jobs/${TASK_ID}/script.js" ]; then
  cp "jobs/${TASK_ID}/script.js" "$RESULT_JS"
fi
if [ ! -s "$RESULT_JS" ] && [ -s work/out/script.js ]; then
  cp work/out/script.js "$RESULT_JS"
fi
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

# ---------- frida 17 需要把 Java bridge 打进脚本 ----------
RUN_JS="$RESULT_JS"
if command -v npm >/dev/null 2>&1; then
  log "打包 frida 脚本（Java bridge）..."
  mkdir -p work/jsbuild
  (cd work/jsbuild && npm init -y >/dev/null 2>&1 && npm install --silent --no-audit --no-fund frida-compile frida-java-bridge >/dev/null 2>&1) || true
  if [ ! -x work/jsbuild/node_modules/.bin/frida-compile ]; then
    (cd work/jsbuild && npm install --silent --no-audit --no-fund frida-compile frida-java-bridge >/dev/null 2>&1) || true
  fi
  if [ -x work/jsbuild/node_modules/.bin/frida-compile ]; then
    {
      if ! grep -q 'frida-java-bridge' "$RESULT_JS"; then
        printf 'import Java from "frida-java-bridge";\nglobalThis.Java = Java;\n'
      fi
      cat "$RESULT_JS"
      printf '\n'
    } > work/jsbuild/entry.js
    if (cd work/jsbuild && ./node_modules/.bin/frida-compile entry.js -o ../script.bundle.js >/dev/null 2>&1) && [ -s work/script.bundle.js ]; then
      RUN_JS="work/script.bundle.js"
      log "打包完成 $(stat -c%s work/script.bundle.js) bytes"
    else
      log "打包失败，回落原脚本"
    fi
  fi
fi

FRIDA_OK=false
FRIDA_OUT="work/out/frida.log"
: > "$FRIDA_OUT"

CLICKS="$(python3 - "$TASK_ID" <<'PY'
import json, sys
try:
    d = json.load(open(f"jobs/{sys.argv[1]}/task.json"))
except Exception:
    d = {}
for c in (d.get("clicks") or []):
    print(c)
PY
)"

if [ "$INSTALLED" = "true" ] && [ "$LAUNCH" = "true" ]; then
  log "attach + hook: $PACKAGE"
  adb logcat -c >/dev/null 2>&1 || true
  timeout $((DURATION + 40)) python3 scripts/run_frida.py "$PACKAGE" "$RUN_JS" "$DURATION" attach > "$FRIDA_OUT" 2>&1 &
  FRIDA_BG=$!
  sleep 7
  UI_IDX=0
  if [ -n "$CLICKS" ]; then
    while IFS= read -r line; do
      [ -z "$line" ] && continue
      UI_IDX=$((UI_IDX + 1))
      log "click: $line"
      python3 scripts/autoclick.py "$line" "work/out/ui_${UI_IDX}.xml" || true
      sleep 4
    done <<< "$CLICKS"
  fi
  wait $FRIDA_BG 2>/dev/null || true
  if ! grep -q '\[frida\] script loaded' "$FRIDA_OUT" 2>/dev/null; then
    log "python 方式未成功，回落 CLI"
    log "python 输出: $(tail -c 600 "$FRIDA_OUT" | tr '\n' ' ')"
    timeout "$DURATION" frida -U -n "$PACKAGE" -l "$RUN_JS" -q -o "work/out/frida-cli.log" 2>&1 || true
    if [ -s work/out/frida-cli.log ]; then
      cat work/out/frida-cli.log >> "$FRIDA_OUT"
    fi
  fi
  if grep -q '\[frida\] script loaded' "$FRIDA_OUT" 2>/dev/null; then FRIDA_OK=true; fi
else
  log "无包可装，跑 frida-ps 验证环境"
  frida-ps -U > work/out/frida-ps.txt 2>&1 || true
  frida -U -l "$RUN_JS" -o "$FRIDA_OUT" -q -n "gadget" 2>/dev/null || true
  if grep -q 'PID' work/out/frida-ps.txt 2>/dev/null; then FRIDA_OK=true; fi
fi

# logcat（清过之后整段抓，只留关键行，避免太大）
adb logcat -d -v time 2>/dev/null | grep -iE "XFT|AndroidRuntime|FATAL|Fatal|SIGSEGV|ActivityTaskManager|DEBUG|libmain|Unsatisfied|native.bridge|nativebridge|ndk_translation|dlopen|crash|Permission|LoadedApk|namespace|Unable to create|clns" | tail -n 1500 > work/out/logcat.txt || true
adb shell "dumpsys dropbox --print data_app_crash" 2>/dev/null | tail -c 12000 > work/out/crash.txt || true
adb shell "dumpsys dropbox --print data_app_native_crash" 2>/dev/null | tail -c 12000 >> work/out/crash.txt || true
{
  echo "--- pkg abi ---"
  adb shell "dumpsys package ${PACKAGE} | grep -iE 'primaryCpuAbi|secondaryCpuAbi|nativeLibrary|codePath='" 2>/dev/null | head -8
  adb shell "ls -la /data/app/*/${PACKAGE}*/lib/ 2>/dev/null; ls -la /data/app/*/${PACKAGE}*/lib/*/ 2>/dev/null" 2>/dev/null | head -10
  echo "--- props ---"
  echo -n "abi64="; adb shell getprop ro.product.cpu.abi 2>/dev/null
  echo -n "abilist="; adb shell getprop ro.product.cpu.abilist 2>/dev/null
  echo -n "bridge="; adb shell getprop ro.dalvik.vm.native.bridge 2>/dev/null
  echo -n "b64list="; adb shell getprop ro.product.cpu.abilist64 2>/dev/null
  adb shell "getprop | grep -iE 'bridge|isa\.|arm' | head -20" 2>/dev/null
} >> work/out/logcat.txt 2>&1

# ---------- 汇总 ----------
python3 - "$TASK_ID" "$PACKAGE" "$INSTALLED" "$FRIDA_OK" <<'PY'
import json, os, sys
task_id, pkg, installed, frida_ok = sys.argv[1:5]
d = {"task_id": task_id, "package": pkg,
     "installed": installed == "true",
     "frida_ran": frida_ok == "true", "frida_log": "", "frida_ps": ""}
for f, k in (("work/out/frida.log", "frida_log"), ("work/out/frida-ps.txt", "frida_ps"), ("work/out/logcat.txt", "logcat"), ("work/out/crash.txt", "crash")):
    if os.path.exists(f):
        d[k] = open(f, encoding="utf-8", errors="ignore").read()[:20000]
json.dump(d, open("work/out/dynamic.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(json.dumps({k: (v[:200] if isinstance(v, str) else v) for k, v in d.items()}, ensure_ascii=False)[:800])
PY

log "完成"
