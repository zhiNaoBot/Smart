#!/usr/bin/env python3
"""汇总 work/out/*.json -> results/<task_id>.json，用 GitHub API 直接写回仓库（不走 git，避免冲突）。"""
import base64, json, os, sys, glob, time
import urllib.request, urllib.error

TASK_ID = os.environ.get("TASK_ID", "")
STAGE = os.environ.get("STAGE", "analyze")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "zhiNaoBot/Smart")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main") or "main"
RUN_URL = f"https://github.com/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
API = "https://api.github.com"

def api(method, path, body=None):
    url = API + path
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {TOKEN}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "apklab-report")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.code, e.read()
            last = e
            try:
                e.read()
            except Exception:
                pass
        except Exception as e:  # IncompleteRead / 超时 / 连接断
            last = e
        time.sleep(1.5 * (attempt + 1))
    print("api 失败", method, path, last)
    return 0, b""

def get_json(path):
    st, body = api("GET", f"/repos/{REPO}/contents/{path}?ref={BRANCH}")
    if st != 200:
        return None, None
    d = json.loads(body)
    return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace")), d.get("sha")

def put_file(path, data: bytes, message=""):
    content = base64.b64encode(data).decode()
    last = None
    for attempt in range(8):
        # 每次都重新取最新 sha：并发写同一个仓库时，别人刚提交过就会冲突
        st, body = api("GET", f"/repos/{REPO}/contents/{path}?ref={BRANCH}")
        sha = None
        if st == 200:
            try:
                sha = json.loads(body).get("sha")
            except Exception:
                pass
        payload = {"message": message or f"apklab {TASK_ID} {path}", "branch": BRANCH, "content": content}
        if sha:
            payload["sha"] = sha
        st, body = api("PUT", f"/repos/{REPO}/contents/{path}", payload)
        if st in (200, 201):
            return True
        last = (st, body[:200])
        time.sleep(1 + attempt * 0.7)
    print(f"put {path} 失败 {last}")
    return False

def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}

res = get_json(f"results/{TASK_ID}.json")[0] or {}
res.setdefault("task_id", TASK_ID)
res["run_url"] = RUN_URL

for name, key in (("static.json", "static"), ("inject.json", "inject"), ("dynamic.json", "dynamic")):
    d = load(f"work/out/{name}")
    if d:
        res[key] = d

files = sorted(os.path.relpath(p, "work/out") for p in glob.glob("work/out/**/*", recursive=True) if os.path.isfile(p))
res["files"] = files
res["stage"] = STAGE
res["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
res["artifact"] = f"apklab-{TASK_ID}-{STAGE}"

os.makedirs(f"results/{TASK_ID}", exist_ok=True)

# 关键产物放 results/<task_id>/ 下，机器人一次 GET 就能取
for f in ("injected.apk", "frida.log", "static.json", "dynamic.json", "logcat.txt", "screen1.png", "screen2.png", "screen3.png", "screen4.png", "screen5.png", "screen6.png", "ui_1.xml", "ui_2.xml", "ui_3.xml", "ui_4.xml"):
    p = f"work/out/{f}"
    if os.path.exists(p):
        put_file(f"results/{TASK_ID}/{f}", open(p, "rb").read())
res["downloads"] = [f for f in ("injected.apk", "frida.log", "static.json", "dynamic.json", "logcat.txt", "screen1.png", "screen2.png", "screen3.png", "screen4.png", "screen5.png", "screen6.png", "ui_1.xml", "ui_2.xml", "ui_3.xml", "ui_4.xml")
                    if os.path.exists(f"work/out/{f}")]

ok = put_file(f"results/{TASK_ID}.json", json.dumps(res, ensure_ascii=False, indent=2).encode())
print("结果写入", f"results/{TASK_ID}.json", "OK" if ok else "失败")
