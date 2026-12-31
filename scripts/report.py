#!/usr/bin/env python3
"""汇总 work/out/*.json -> results/<task_id>.json 并 commit 回仓库。"""
import json, os, subprocess, sys, glob

TASK_ID = os.environ.get("TASK_ID", "")
STAGE = os.environ.get("STAGE", "analyze")
RUN_URL = os.environ.get("GITHUB_SERVER_URL", "https://github.com") + "/" + os.environ.get("GITHUB_REPOSITORY", "") + "/actions/runs/" + os.environ.get("GITHUB_RUN_ID", "")

def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}

res_path = f"results/{TASK_ID}.json"
os.makedirs("results", exist_ok=True)
res = load(res_path) if os.path.exists(res_path) else {}
res.setdefault("task_id", TASK_ID)
res.setdefault("run_url", RUN_URL)

static = load("work/out/static.json")
if static:
    res["static"] = static
inject = load("work/out/inject.json")
if inject:
    res["inject"] = inject
dynamic = load("work/out/dynamic.json")
if dynamic:
    res["dynamic"] = dynamic

files = sorted(os.path.relpath(p, "work/out") for p in glob.glob("work/out/**/*", recursive=True) if os.path.isfile(p))
res["files"] = files
res["stage"] = STAGE
res["updated_at"] = subprocess.check_output(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"]).decode().strip()
res["artifact"] = f"apklab-{TASK_ID}-{STAGE}"

# 关键产物直接放 results/<task_id>/ 下，机器人一次 GET 就能取
import shutil
os.makedirs(f"results/{TASK_ID}", exist_ok=True)
for f in ("injected.apk", "frida.log", "static.json", "dynamic.json"):
    p = f"work/out/{f}"
    if os.path.exists(p):
        shutil.copy(p, f"results/{TASK_ID}/{f}")
res["downloads"] = [f for f in ("injected.apk", "frida.log", "static.json", "dynamic.json")
                    if os.path.exists(f"results/{TASK_ID}/{f}")]

open(res_path, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=2))
print(f"结果写入 {res_path}: files={files}")

# commit + push
def run(*args):
    return subprocess.run(args, check=False, capture_output=True, text=True)

run("git", "config", "user.email", "apklab@users.noreply.github.com")
run("git", "config", "user.name", "apklab")
run("git", "add", "-A", "results")
st = run("git", "status", "--porcelain")
if not st.stdout.strip():
    print("没有变更需要提交")
    sys.exit(0)
run("git", "commit", "-m", f"result: {TASK_ID} ({STAGE})")
for i in range(3):
    r = run("git", "push")
    if r.returncode == 0:
        print("已推送到仓库")
        break
    print("push 失败，重试:", r.stderr[-300:])
    run("git", "pull", "--rebase", "--autostash")
else:
    print("push 最终失败:", r.stderr[-300:])
