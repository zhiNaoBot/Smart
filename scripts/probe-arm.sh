#!/usr/bin/env bash
# 探测：x86_64 模拟器镜像能不能跑 arm64-only 的 APK
set -uo pipefail
APK="${APK:-work/app.apk}"
PKG="${PKG:-com.XFT.Kernel}"

echo "== props"
adb wait-for-device
adb shell 'while [ "$(getprop sys.boot_completed)" != "1" ]; do sleep 2; done' || true
for p in ro.product.cpu.abi ro.product.cpu.abilist ro.dalvik.vm.native.bridge ro.enable.native.bridge.exec ro.dalvik.vm.isa.arm64 ro.dalvik.vm.isa.arm; do
  echo "$p=$(adb shell getprop $p | tr -d '\r')"
done
echo "== libs"
adb shell "ls /system/lib64/ | grep -iE 'ndk|houdini|bridge'" || true
adb shell "ls /system/lib64/arm64/ 2>/dev/null | head -5" || true
adb shell "ls /system/lib/ | grep -iE 'ndk|houdini|bridge'" || true

echo "== install"
adb install -r -g "$APK" 2>&1 | tail -3
adb shell "dumpsys package $PKG | grep -iE 'primaryCpuAbi|secondaryCpuAbi|codePath='" || true
adb shell "pm list packages | grep $PKG" || true

echo "== launch"
adb logcat -c || true
ACT=$(adb shell "cmd package resolve-activity --brief $PKG" | tail -1 | tr -d '\r')
echo "activity=$ACT"
adb shell "am start -n $ACT" 2>&1 | tail -3
sleep 20

echo "== logcat grep"
adb logcat -d -v time 2>/dev/null | grep -iE "XFT|libmain|Unsatisfied|FATAL|AndroidRuntime|native.?bridge|dlopen" | tail -40

echo "== ps"
adb shell "ps -A | grep -i $PKG" || true
echo "== screens"
adb exec-out screencap -p > work/probe-screen.png 2>/dev/null || true
echo "PROBE_DONE"
