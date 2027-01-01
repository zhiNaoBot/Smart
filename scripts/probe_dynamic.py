#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在真设备上跑一次动态探针：attach/spawn → 掏模块 → 掏 libmain 导出 → 抓 RegisterNatives 注册表

不依赖 Java bridge（frida 17 把它拆出去了，裸 Java.use 会炸），全走 native API。
输出 out/probe.json，同时把每条事件实时打到 stdout。
"""
from __future__ import annotations

import json
import os
import sys
import time

OUT = "out/probe.json"

JS = r"""
(function () {
  function send2(o) { try { send(o); } catch (e) {} }

  // frida 17 把 findExportByName 收起来了，统一走这一层（不然 attach 直接 not a function）
  function getMod(name) {
    var ms = Process.enumerateModules();
    for (var i = 0; i < ms.length; i++) if (ms[i].name === name) return ms[i];
    return null;
  }

  function findExport(name, modName) {
    var tries = [];
    if (modName) {
      var m = getMod(modName);
      if (m && typeof m.findExportByName === "function") tries.push(function () { return m.findExportByName(name); });
    }
    if (typeof Module.findGlobalExportByName === "function") tries.push(function () { return Module.findGlobalExportByName(name); });
    if (typeof Module.getGlobalExportByName === "function") tries.push(function () { return Module.getGlobalExportByName(name); });
    if (typeof Module.findExportByName === "function") tries.push(function () { return Module.findExportByName(null, name); });
    for (var i = 0; i < tries.length; i++) {
      try { var r = tries[i](); if (r) return r; } catch (e) {}
    }
    return null;
  }

  // frida 16.1+ enumerateExports 是异步的，直接当同步用会拿到 Promise
  // frida 17 把静态 enumerateExports 挪到模块实例上了，两边都试，别假设
  function enumExports(name, cb) {
    var calls = [];
    var m = getMod(name);
    if (m) {
      if (typeof m.enumerateExports === "function") calls.push(function () { return m.enumerateExports(); });
      if (typeof m.enumerateSymbols === "function") calls.push(function () { return m.enumerateSymbols(); });
    }
    if (typeof Module.enumerateExports === "function") calls.push(function () { return Module.enumerateExports(name); });
    if (!calls.length) { send2({type: "exports_err", lib: name, err: "这个 frida 版本没有枚举接口"}); return; }
    var errs = [];
    function attempt(i) {
      if (i >= calls.length) { send2({type: "exports_err", lib: name, err: "全试过了: " + errs.join(" / ")}); return; }
      try {
        var r = calls[i]();
        if (r && typeof r.then === "function") {
          r.then(cb).catch(function (e) { errs.push(String(e)); attempt(i + 1); });
        } else if (r) { cb(r); } else { attempt(i + 1); }
      } catch (e) { errs.push(String(e)); attempt(i + 1); }
    }
    attempt(0);
  }

  function dumpModules() {
    var mods = Process.enumerateModules();
    var hot = mods.filter(function (m) {
      return /libmain|libnative|libapp|libil2cpp|libmsaoaid|libshell|libjiagu|libDexHelper|libexec|libnesec|libsec/i.test(m.name);
    });
    send2({type: "env", pid: Process.id, arch: Process.arch, ptrSize: Process.pointerSize,
           module_count: mods.length});
    send2({type: "modules_hot", count: hot.length,
           list: hot.map(function (m) { return {name: m.name, base: String(m.base), size: m.size, path: m.path}; })});
    hot.forEach(function (m) {
      enumExports(m.name, function (ex) {
        var arr = ex || [];
        send2({type: "exports", lib: m.name, total: arr.length,
               sample: arr.slice(0, 150).map(function (e) { return e.name + "|" + e.type; })});
      });
    });
  }

  // JNI RegisterNatives：把 native 方法注册表整张掏出来（这就是写 hook 的索引）
  function hookRegisterNatives() {
    var f = findExport("_ZN3art3JNI15RegisterNativesEP7_JNIEnvP7_jclassPK15JNINativeMethodi", "libart.so")
         || findExport("RegisterNatives", "libart.so")
         || findExport("RegisterNatives");
    if (!f) { send2({type: "reg_err", err: "no RegisterNatives"}); return; }
    send2({type: "reg_hooked", addr: String(f)});
    Interceptor.attach(f, {
      onEnter: function (a) {
        try {
          var arr = a[2], cnt = a[3].toInt32();
          var step = Process.pointerSize * 3;
          var names = [];
          for (var i = 0; i < cnt && i < 60; i++) {
            var e = arr.add(i * step);
            var nm = e.readPointer();
            var sg = e.add(Process.pointerSize).readPointer();
            names.push((nm.isNull() ? "?" : nm.readCString()) + (sg.isNull() ? "" : sg.readCString()));
          }
          send2({type: "register_natives", count: cnt, methods: names});
        } catch (e) { send2({type: "reg_parse_err", err: String(e)}); }
      }
    });
  }

  function hookDlopen() {
    ["android_dlopen_ext", "dlopen"].forEach(function (n) {
      var p = findExport(n);
      if (!p) return;
      try {
        Interceptor.attach(p, {
          onEnter: function (a) {
            try { var s = a[0].readCString(); this._p = s;
              if (/libmain|\.so/.test(s || "")) send2({type: "dlopen", name: n, path: s});
            } catch (e) {}
          }
        });
      } catch (e) {}
    });
  }

  try { hookRegisterNatives(); } catch (e) { send2({type: "reg_err", err: String(e)}); }
  try { hookDlopen(); } catch (e) {}
  // 兜底：等不到就主动把它拉起来（有些包要点了按钮才 loadLibrary，慢一步就白等）
  function forceLoad() {
    var mods = Process.enumerateModules();
    var has = mods.some(function (m) { return /libmain\.so/i.test(m.name); });
    if (has) { send2({type: "force_load", skipped: "已经在内存里"}); return; }
    var tries = ["libmain.so", "libnative.so", "libapp.so"];
    tries.forEach(function (n) {
      try {
        var h = Module.load(n);
        send2({type: "force_load", lib: n, handle: String(h)});
        try {
          var jl = findExport("JNI_OnLoad", n);
          if (jl) { send2({type: "has_JNI_OnLoad", lib: n, addr: String(jl)}); }
        } catch (e) {}
        enumExports(n, function (ex) {
          send2({type: "exports", lib: n, total: (ex || []).length,
                 sample: (ex || []).slice(0, 150).map(function (e) { return e.name + "|" + e.type; })});
        });
      } catch (e) { send2({type: "force_load_err", lib: n, err: String(e)}); }
    });
  }

  setTimeout(function () { try { dumpModules(); } catch (e) { send2({type: "dump_err", err: String(e)}); } }, 1200);
  setTimeout(function () { try { dumpModules(); } catch (e) {} }, 6000);
  setTimeout(function () { try { forceLoad(); } catch (e) {} }, 30000);
  setTimeout(function () { try { dumpModules(); } catch (e) {} }, 40000);
})();
"""


def main() -> int:
    pkg = sys.argv[1] if len(sys.argv) > 1 else ""
    dur = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    pid_arg = (sys.argv[3] if len(sys.argv) > 3 else "").strip()
    os.makedirs("out", exist_ok=True)
    events: list[dict] = []
    info: dict = {"package": pkg, "duration": dur, "attach_mode": None, "ok": False}

    try:
        import frida
    except Exception as e:
        info["error"] = f"没有 frida 客户端: {e}"
        json.dump(info, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(info, ensure_ascii=False))
        return 0

    info["frida"] = frida.__version__

    dev = None
    for name, getter in (("usb", frida.get_usb_device), ("remote", lambda **kw: frida.get_device_manager().add_remote_device("127.0.0.1:27042"))):
        try:
            dev = getter(timeout=15) if name == "usb" else getter()
            info["device"] = dev.name if hasattr(dev, "name") else name
            info["device_kind"] = name
            break
        except Exception as e:
            info.setdefault("device_errors", {})[name] = str(e)
    if dev is None:
        json.dump(info, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(info, ensure_ascii=False))
        return 0

    def on_msg(msg, data):
        if msg.get("type") == "send":
            p = msg.get("payload") or {}
            p["_t"] = round(time.time(), 2)
            events.append(p)
            t = p.get("type")
            if t == "env":
                print(f"[env] pid={p.get('pid')} arch={p.get('arch')} modules={p.get('module_count')}")
            elif t == "modules_hot":
                print(f"[hot] {p.get('count')} 个关键库: " + ", ".join(x["name"] for x in p.get("list", [])[:12]))
            elif t == "exports":
                print(f"[exports] {p.get('lib')} 共 {p.get('total')} 个导出")
            elif t == "register_natives":
                print(f"[JNI] RegisterNatives 注册了 {p.get('count')} 个方法: " + ", ".join(p.get("methods", [])[:15]))
            elif t == "force_load":
                print(f"[force] 主动加载 {p.get('lib')} -> {p.get('handle')} {p.get('skipped','')}")
            elif t == "force_load_err":
                print(f"[force失败] {p.get('lib')}: {p.get('err')}")
            elif t == "has_JNI_OnLoad":
                print(f"[JNI_OnLoad] {p.get('lib')} @ {p.get('addr')}")
            elif t == "dlopen":
                print(f"[dlopen] {p.get('path')}")
        elif msg.get("type") == "error":
            events.append({"type": "script_error", "err": str(msg.get("description"))[:400]})

    session = None

    # 已经跑起来的进程优先 attach（spawn 失败时这是唯一的路，而且 spawn 拉不起无 launcher 的包）
    if pid_arg.isdigit():
        try:
            info["attach_mode"] = "attach-pid"
            info["pid"] = int(pid_arg)
            session = dev.attach(int(pid_arg))
            script = session.create_script(JS)
            script.on("message", on_msg)
            script.load()
            print(f"[attach] 已挂上 pid={pid_arg}")
            time.sleep(dur)
            try:
                session.detach()
            except Exception:
                pass
            session = None
        except Exception as e:
            info["attach_pid_error"] = str(e)
            print(f"[attach-pid失败] {e}")

    if session is None and not info.get("pid"):
        try:
            pid = dev.spawn([pkg])
            info["attach_mode"] = "spawn"
            info["pid"] = pid
            print(f"[spawn] pid={pid}")
            time.sleep(1.5)
            session = dev.attach(pid)
            script = session.create_script(JS)
            script.on("message", on_msg)
            script.load()
            dev.resume(pid)
            print("[resume] 已放行")
            time.sleep(dur)
        except Exception as e:
            info["spawn_error"] = str(e)
            print(f"[spawn失败] {e}，改 attach 已运行进程")
            try:
                session = dev.attach(pkg)
                info["attach_mode"] = "attach"
                script = session.create_script(JS)
                script.on("message", on_msg)
                script.load()
                time.sleep(dur)
            except Exception as e2:
                info["attach_error"] = str(e2)
                print(f"[attach失败] {e2}")

    if session:
        try:
            session.detach()
        except Exception:
            pass

    hot = [e for e in events if e.get("type") == "modules_hot"]
    regs = [e for e in events if e.get("type") == "register_natives"]
    exports = [e for e in events if e.get("type") == "exports"]
    dl = [e for e in events if e.get("type") == "dlopen"]

    info["events"] = len(events)
    info["hot_libs"] = hot[-1]["list"] if hot else []
    info["libmain_loaded"] = any("libmain" in (h.get("name") or "") for h in info["hot_libs"])
    info["jni_registrations"] = sum(r.get("count", 0) for r in regs)
    info["jni_methods"] = [m for r in regs for m in r.get("methods", [])][:120]
    info["exports_libs"] = {e["lib"]: e.get("total") for e in exports}
    info["dlopen_seen"] = [d.get("path") for d in dl][-30:]
    info["ok"] = bool(events)

    if info["libmain_loaded"]:
        info["结论"] = "libmain.so 已在本进程内加载 —— 原生 arm64 设备跑通了，动态可继续"
    elif info.get("attach_mode"):
        info["结论"] = "frida 已挂上，但目标库没看到（可能启动即崩或库在别的进程）"
    else:
        info["结论"] = "frida 没挂上"

    json.dump({"info": info, "events": events[-200:]}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({k: info[k] for k in ("ok", "attach_mode", "libmain_loaded", "jni_registrations", "结论") if k in info}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
