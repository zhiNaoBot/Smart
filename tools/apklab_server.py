#!/usr/bin/env python3
"""apklab 调度服务：给 Smart 机器人一个本机 HTTP 入口，多用户并发。

跑在机器人所在的机器上（127.0.0.1:8899），零第三方依赖，只用标准库。

  export APKLAB_TOKEN=ghp_xxx
  python3 apklab_server.py --port 8899 --workers 4

接口（JSON）:
  POST /api/submit
      {"apk": "/abs/path/app.apk"}            # 或 "apk_b64": "<base64>"
      {"script": "<js 内容>", "mode": "run", "duration": 25,
       "package": "com.xxx", "user": "tg:12345"}
      -> {"ok": true, "task_id": "t-...", "state": "queued"}

  GET  /api/task/<task_id>     -> 该任务状态+结果（同 results/<id>.json）
  GET  /api/tasks              -> 所有任务一览
  GET  /api/health             -> {"ok": true, "workers": n, "queued": n}

每个任务 = 一次独立的 GitHub Actions run = 一台独立模拟器，
所以多个用户同时来就是多台模拟器并行，互不干扰（公开仓库并发上限 20）。
"""
import argparse, base64, json, os, queue, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import apklab_client as lab

TASKS = {}          # task_id -> {"task_id","state","user","mode","submitted","result","error"}
LOCK = threading.Lock()
WORK_Q = queue.Queue()
STATE_FILE = os.environ.get("APKLAB_STATE", os.path.expanduser("~/.apklab-tasks.json"))


def _save():
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(TASKS, f, ensure_ascii=False)
    except Exception:
        pass


def _load():
    try:
        with open(STATE_FILE) as f:
            TASKS.update(json.load(f))
    except Exception:
        pass


def new_task_id(user=""):
    tag = "".join(c for c in str(user).lower() if c.isalnum())[-6:] or "u"
    return f"t-{time.strftime('%m%d%H%M')}-{tag}-{uuid.uuid4().hex[:6]}"


def worker(idx):
    while True:
        job = WORK_Q.get()
        tid = job["task_id"]
        try:
            with LOCK:
                TASKS[tid]["state"] = "submitting"
            lab.submit(
                tid,
                apk=job.get("apk"),
                script=job.get("script"),
                mode=job.get("mode", "run"),
                package=job.get("package", ""),
                duration=int(job.get("duration", 25)),
                inject=bool(job.get("inject")),
            )
            with LOCK:
                TASKS[tid]["state"] = "running"
            r = lab.wait(tid, timeout=int(job.get("timeout", 900)))
            with LOCK:
                TASKS[tid]["state"] = "done"
                TASKS[tid]["result"] = r
            _save()
        except Exception as e:
            with LOCK:
                TASKS[tid]["state"] = "failed"
                TASKS[tid]["error"] = str(e)[:500]
            _save()
        finally:
            WORK_Q.task_done()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/health"):
            return self._send(200, {"ok": True, "workers": N_WORKERS, "queued": WORK_Q.qsize()})
        if self.path.startswith("/api/tasks"):
            with LOCK:
                return self._send(200, {"ok": True, "tasks": {k: {kk: vv for kk, vv in v.items() if kk != "result"} for k, v in TASKS.items()}})
        if self.path.startswith("/api/task/"):
            tid = self.path.rsplit("/", 1)[-1]
            with LOCK:
                t = TASKS.get(tid)
            if not t:
                return self._send(404, {"ok": False, "error": "unknown task"})
            return self._send(200, {"ok": True, **t})
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/api/submit"):
            return self._send(404, {"ok": False, "error": "not found"})
        n = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, {"ok": False, "error": "bad json"})
        user = body.get("user", "")
        tid = body.get("task_id") or new_task_id(user)
        apk = body.get("apk")
        if body.get("apk_b64"):
            apk = f"/tmp/apklab-{tid}.apk"
            with open(apk, "wb") as f:
                f.write(base64.b64decode(body["apk_b64"]))
        if not apk and not body.get("apk_url"):
            return self._send(400, {"ok": False, "error": "need apk / apk_b64 / apk_url"})
        with LOCK:
            TASKS[tid] = {"task_id": tid, "state": "queued", "user": user,
                          "mode": body.get("mode", "run"), "submitted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        WORK_Q.put({"task_id": tid, "apk": apk, "apk_url": body.get("apk_url", ""),
                    "script": body.get("script"), "mode": body.get("mode", "run"),
                    "package": body.get("package", ""), "duration": body.get("duration", 25),
                    "inject": body.get("inject"), "timeout": body.get("timeout", 900)})
        _save()
        return self._send(200, {"ok": True, "task_id": tid, "state": "queued"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    _load()
    N_WORKERS = a.workers
    for i in range(a.workers):
        threading.Thread(target=worker, args=(i,), daemon=True).start()
    print(f"apklab server on http://{a.host}:{a.port} workers={a.workers}", flush=True)
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()
