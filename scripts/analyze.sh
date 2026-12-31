#!/usr/bin/env bash
# 静态分析：包信息、签名、权限、so、类名、可疑字符串
set -euo pipefail
mkdir -p work/out work/dec

echo "== 解包 =="
java -jar "${APKTOOL_JAR:-/usr/local/bin/apktool.jar}" d -f -q work/app.apk -o work/dec || true

echo "== aapt2 badging =="
aapt2 dump badging work/app.apk > work/out/badging.txt 2>/dev/null || true

echo "== 签名 =="
apksigner verify --print-certs work/app.apk > work/out/certs.txt 2>/dev/null || \
  echo "未签名或签名校验失败" > work/out/certs.txt

echo "== 生成 static.json =="
python3 - <<'PY'
import json, os, re, subprocess, glob

out = {}
badging = open("work/out/badging.txt", encoding="utf-8", errors="ignore").read()
pkg = re.search(r"package: name='([^']*)'", badging)
out["package"] = pkg.group(1) if pkg else ""
ver = re.search(r"versionName='([^']*)'", badging)
out["version"] = ver.group(1) if ver else ""
out["sdk"] = re.findall(r"(?:sdkVersion|targetSdkVersion):'([^']*)'", badging)
perms = re.findall(r"uses-permission: name='([^']*)'", badging)
out["permissions"] = sorted(set(perms))

# manifest
mf = ""
mfp = "work/dec/AndroidManifest.xml"
if os.path.exists(mfp):
    mf = open(mfp, encoding="utf-8", errors="ignore").read()
app_name = re.search(r'android:name="([^"]*)"', mf)
out["application_class"] = app_name.group(1) if app_name else ""
out["activities"] = re.findall(r'<activity[^>]*android:name="([^"]*)"', mf)[:80]
out["services"] = re.findall(r'<service[^>]*android:name="([^"]*)"', mf)[:80]
out["receivers"] = re.findall(r'<receiver[^>]*android:name="([^"]*)"', mf)[:80]
launch = re.search(r'<activity[^>]*android:name="([^"]*)"[^>]*>\s*<intent-filter>.*?android.intent.action.MAIN.*?android.intent.category.LAUNCHER', mf, re.S)
out["launch_activity"] = launch.group(1) if launch else ""

# 原生库
libs = []
for p in glob.glob("work/dec/lib/**/*.so", recursive=True):
    libs.append(os.path.relpath(p, "work/dec"))
out["native_libs"] = sorted(libs)

# smali 类名（截断）
classes = []
for p in glob.glob("work/dec/smali*/**/*.smali", recursive=True):
    txt = open(p, encoding="utf-8", errors="ignore").read(200)
    m = re.search(r"\.class .* L([^;]+);", txt)
    if m:
        classes.append(m.group(1).replace("/", "."))
out["class_count"] = len(classes)
out["classes_sample"] = sorted(classes)[:200]

# 可疑关键字（反调试/校验/加密）
keys = ["frida", "xposed", "debug", "root", "isValid", "verify", "signature", "check",
        "license", "vip", "pro", "premium", "decrypt", "encrypt", "AES", "RSA",
        "pay", "purchase", "billing", "hook", "ptrace", "magisk", "emulator"]
hits = {}
for p in glob.glob("work/dec/smali*/**/*.smali", recursive=True):
    try:
        t = open(p, encoding="utf-8", errors="ignore").read()
    except Exception:
        continue
    for k in keys:
        if k.lower() in t.lower():
            hits.setdefault(k, 0)
            hits[k] += 1
out["keyword_hits"] = hits

# strings.xml 里一些链接
urls = set()
for p in glob.glob("work/dec/res/values*/strings.xml"):
    t = open(p, encoding="utf-8", errors="ignore").read()
    urls.update(re.findall(r"https?://[^\s\"<]+", t))
out["urls"] = sorted(urls)[:50]

# 签名
try:
    out["certs"] = open("work/out/certs.txt", encoding="utf-8", errors="ignore").read()[:2000]
except Exception:
    out["certs"] = ""

json.dump(out, open("work/out/static.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
if out["package"]:
    open("work/out/package.txt", "w").write(out["package"])
print(json.dumps({k: out[k] for k in ("package", "version", "class_count", "native_libs")}, ensure_ascii=False))
PY

# 给 dynamic 阶段用：原包也放进产物（若后面做了注入，inject.sh 会用注入版覆盖 app.apk）
if [ -s work/app.apk ] && [ ! -s work/out/app.apk ]; then
  cp work/app.apk work/out/app.apk
fi
if [ -s work/script.js ] && [ ! -s work/out/script.js ]; then
  cp work/script.js work/out/script.js
fi
echo "静态分析完成"
