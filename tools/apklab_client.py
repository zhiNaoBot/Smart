#!/usr/bin/env python3
"""apklab 客户端：机器人侧调用 GitHub Actions 的封装。零依赖（urllib）。

用法：
  export APKLAB_TOKEN=ghp_xxx
  python3 apklab_client.py run <task_id> [--apk /path/app.apk] [--mode run] [--script script.js] [--duration 25]
  python3 apklab_client.py status <task_id>
  python3 apklab_client.py wait <task_id>
"""
import base64, json, os, sys, time, urllib.request, urllib.error

REPO = os.environ.get("APKLAB_REPO", "zhiNaoBot/Smart")
BRANCH = os.environ.get("APKLAB_BRANCH", "main")
TOKEN = os.environ.get("APKLAB_TOKEN", "")
API = "https://api.github.com"

def _req(method, path, body=None, raw=False):
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {TOKEN}")
        req.add_header("Accept", "application/vnd.github.raw" if raw else "application/vnd.github+json")
        req.add_header("User-Agent", "apklab-client")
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
        except Exception as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    return 0, str(last).encode()

def put_file(task_id, name, content_bytes):
    b64 = base64.b64encode(content_bytes).decode()
    # 先看有没有已存在的文件（需要 sha 才能更新）
    path = f"/repos/{REPO}/contents/jobs/{task_id}/{name}"
    st, body = _req("GET", path + f"?ref={BRANCH}")
    payload = {"message": f"job {task_id}/{name}", "branch": BRANCH, "content": b64}
    if st == 200:
        try:
            sha = json.loads(body).get("sha")
            if sha:
                payload["sha"] = sha
        except Exception:
            pass
    st, body = _req("PUT", path, payload)
    if st not in (200, 201):
        raise RuntimeError(f"put {name} 失败 {st}: {body[:200]}")
    return st

def submit(task_id, apk=None, apk_url="", script=None, mode="run", package="", duration=25, inject=False, extra=None):
    task = {"mode": mode, "duration": duration}
    if extra:
        task.update(extra)
    if package: task["package"] = package
    if apk_url: task["apk_url"] = apk_url
    if inject: task["inject"] = True
    if script is not None:
        put_file(task_id, "script.js", script if isinstance(script, bytes) else script.encode())
    if apk:
        put_file(task_id, "apk", open(apk, "rb").read())
    put_file(task_id, "task.json", json.dumps(task, ensure_ascii=False).encode())
    st, body = _req("POST", f"/repos/{REPO}/actions/workflows/apklab.yml/dispatches",
                    {"ref": BRANCH, "inputs": {"task_id": task_id, "mode": "auto"}})
    if st != 204:
        raise RuntimeError(f"dispatch 失败 {st}: {body[:200]}")
    return True

def status(task_id):
    st, body = _req("GET", f"/repos/{REPO}/contents/results/{task_id}.json?ref={BRANCH}")
    if st == 404:
        return None
    if st != 200:
        return {"error": f"HTTP {st}"}
    d = json.loads(body)
    content = base64.b64decode(d["content"]).decode("utf-8", "replace")
    return json.loads(content)

def wait(task_id, timeout=900, interval=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = status(task_id)
        if r and r.get("stage") == "dynamic" and r.get("dynamic") is not None:
            return r
        if r and r.get("stage") == "analyze" and r.get("mode") in ("static", "inject"):
            return r
        time.sleep(interval)
    return status(task_id)

def download(task_id, name, out):
    st, body = _req("GET", f"/repos/{REPO}/contents/results/{task_id}/{name}?ref={BRANCH}", raw=True)
    if st != 200:
        raise RuntimeError(f"下载 {name} 失败 {st}")
    open(out, "wb").write(body)
    return out

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    cmd, task_id = sys.argv[1], sys.argv[2]
    args = sys.argv[3:]
    def opt(name, default=None):
        return args[args.index(name)+1] if name in args else default
    if cmd == "run":
        apk = opt("--apk"); mode = opt("--mode", "run"); script = opt("--script")
        dur = int(opt("--duration", "25")); pkg = opt("--package", "")
        inj = "--inject" in args
        sc = open(script).read() if script else None
        submit(task_id, apk=apk, script=sc, mode=mode, package=pkg, duration=dur, inject=inj)
        print("已提交，等待结果...")
        r = wait(task_id)
        print(json.dumps(r, ensure_ascii=False, indent=2)[:4000])
    elif cmd == "status":
        print(json.dumps(status(task_id), ensure_ascii=False, indent=2)[:5000])
    elif cmd == "wait":
        print(json.dumps(wait(task_id), ensure_ascii=False, indent=2)[:5000])
    else:
        print(__doc__)
