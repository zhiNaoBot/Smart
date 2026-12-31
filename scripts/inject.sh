#!/usr/bin/env bash
# frida-gadget 注入（免 root）+ 重签名
set -euo pipefail
mkdir -p work/out work/inj

rm -rf work/inj
java -jar "${APKTOOL_JAR:-/usr/local/bin/apktool.jar}" d -f -q work/app.apk -o work/inj

# ---- frida 版本 ----
FV="${FRIDA_VERSION:-}"
if [ -z "$FV" ]; then
  FV="$(curl -s --max-time 30 https://api.github.com/repos/frida/frida/releases/latest | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1)"
fi
[ -z "$FV" ] && FV="17.32.3"
echo "frida version: $FV"

download_gadget() {
  local abi="$1" arch="$2"
  local url="https://github.com/frida/frida/releases/download/${FV}/frida-gadget-${FV}-android-${arch}.so.xz"
  mkdir -p "work/inj/lib/${abi}"
  curl -fL --retry 3 --max-time 300 -o "work/gadget-${abi}.xz" "$url"
  xz -dc "work/gadget-${abi}.xz" > "work/inj/lib/${abi}/libfrida-gadget.so"
  echo "  + ${abi}/libfrida-gadget.so $(stat -c%s "work/inj/lib/${abi}/libfrida-gadget.so") bytes"
}

# 原包有哪些 ABI，就补哪些；同时补上常见真机 ABI
declare -A ABI_MAP=( [arm64-v8a]=arm64 [armeabi-v7a]=arm [x86_64]=x86_64 [x86]=x86 )
for abi in arm64-v8a armeabi-v7a x86_64; do
  download_gadget "$abi" "${ABI_MAP[$abi]}" || echo "下载 $abi gadget 失败，跳过"
done

# ---- 改 smali：插入 GadgetApp ----
python3 - <<'PY'
import re, os, glob

mfp = "work/inj/AndroidManifest.xml"
mf = open(mfp, encoding="utf-8", errors="ignore").read()
m = re.search(r'<application[^>]*android:name="([^"]+)"', mf)
orig = m.group(1) if m else ""
print("原 Application:", orig or "(无)")

def to_desc(name):
    return "L" + name.replace(".", "/") + ";"

super_cls = to_desc(orig) if orig else "Landroid/app/Application;"

smali = f""".class public Lcom/apklab/GadgetApp;
.super {super_cls}
.source "GadgetApp.java"

.method public constructor <init>()V
    .locals 0

    invoke-direct {{p0}}, {super_cls}-><init>()V

    return-void
.end method

.method protected attachBaseContext(Landroid/content/Context;)V
    .locals 1

    invoke-super {{p0, p1}}, {super_cls}->attachBaseContext(Landroid/content/Context;)V

    const-string v0, "frida-gadget"

    invoke-static {{v0}}, Ljava/lang/System;->loadLibrary(Ljava/lang/String;)V

    return-void
.end method
"""
os.makedirs("work/inj/smali/com/apklab", exist_ok=True)
# apktool 解码后 smali 目录可能是 smali / smali_classes2 ...
open("work/inj/smali/com/apklab/GadgetApp.smali", "w", encoding="utf-8").write(smali)

if 'android:name=' in mf and orig:
    mf2 = mf.replace(f'android:name="{orig}"', 'android:name="com.apklab.GadgetApp"', 1)
else:
    mf2 = mf.replace('<application', '<application android:name="com.apklab.GadgetApp"', 1)
open(mfp, "w", encoding="utf-8").write(mf2)
print("Manifest 已改写 -> com.apklab.GadgetApp")
PY

# ---- 回编译 ----
java -jar "${APKTOOL_JAR:-/usr/local/bin/apktool.jar}" b work/inj -o work/unsigned.apk

# ---- 对齐 + 签名 ----
[ -f work/lab.keystore ] || keytool -genkeypair -v -keystore work/lab.keystore \
  -alias lab -keyalg RSA -keysize 2048 -validity 10000 \
  -storepass labpass -keypass labpass -dname "CN=apklab, OU=lab, O=lab, C=CN" >/dev/null 2>&1

zipalign -f 4 work/unsigned.apk work/aligned.apk
apksigner sign --ks work/lab.keystore --ks-pass pass:labpass --key-pass pass:labpass \
  --out work/out/injected.apk work/aligned.apk
apksigner verify work/out/injected.apk && echo "重签名校验通过"

cp work/out/injected.apk work/out/app.apk

# 记一下注入信息
cat > work/out/inject.json <<EOF
{"injected": true, "frida_version": "${FV}", "abis": ["arm64-v8a","armeabi-v7a","x86_64"], "class": "com.apklab.GadgetApp"}
EOF
ls -lh work/out/injected.apk
