#!/usr/bin/env python3
"""在模拟器里 spawn 目标包、加载 frida 脚本、跑指定秒数，打印所有消息。"""
import json, sys, time

def main():
    pkg, jsfile, duration = sys.argv[1], sys.argv[2], int(sys.argv[3])
    try:
        import frida
    except Exception as e:
        print("[frida] import frida 失败:", e)
        return 2

    src = open(jsfile, encoding="utf-8", errors="ignore").read()
    print(f"[frida] connect device, package={pkg} duration={duration}s", flush=True)
    device = frida.get_usb_device(timeout=15)
    pid = device.spawn([pkg])
    print(f"[frida] spawned pid={pid}", flush=True)
    session = device.attach(pid)

    def on_message(message, data):
        try:
            print("[frida-msg] " + json.dumps(message, ensure_ascii=False), flush=True)
        except Exception:
            print("[frida-msg] " + str(message), flush=True)

    script = session.create_script(src)
    script.on("message", on_message)
    script.load()
    print("[frida] script loaded", flush=True)
    device.resume(pid)

    try:
        time.sleep(duration)
    finally:
        try:
            session.detach()
        except Exception:
            pass
    print("[frida] done", flush=True)
    return 0

if __name__ == "__main__":
    sys.exit(main())
