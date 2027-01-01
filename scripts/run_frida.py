#!/usr/bin/env python3
"""在模拟器里跑 frida 脚本。

  run_frida.py <pkg> <jsfile> <duration> [spawn|attach]

attach（默认推荐）：先用 am start 让系统正常启动 app（这样 arm64 应用会走 native bridge
转译层），再 attach 到进程挂脚本。spawn 会让 frida 自己拉进程，在 x86_64 模拟器上跑
arm64-only 应用时 ABI 转译不生效（dlopen 找不到 so），所以默认走 attach。
"""
import json, subprocess, sys, time


def log(*a):
    print(*a, flush=True)


def main():
    pkg, jsfile, duration = sys.argv[1], sys.argv[2], int(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else "attach"
    try:
        import frida
    except Exception as e:
        log("[frida] import frida 失败:", e)
        return 2

    src = open(jsfile, encoding="utf-8", errors="ignore").read()
    log(f"[frida] connect device, package={pkg} duration={duration}s mode={mode}")

    device = None
    for i in range(1, 11):
        try:
            device = frida.get_usb_device(timeout=5)
            log(f"[frida] device ok: {device}")
            break
        except Exception as e:
            log(f"[frida] get_usb_device 第 {i} 次失败: {e}")
            time.sleep(3)
    if device is None:
        log("[frida] 找不到设备")
        return 3

    def find_pid(timeout=25):
        t0 = time.time()
        last_err = None
        n = 0
        while time.time() - t0 < timeout:
            try:
                procs = device.enumerate_processes()
                n = len(procs)
                for p in procs:
                    if p.name == pkg or p.name.endswith(":" + pkg):
                        return p.pid
            except Exception as e:
                last_err = e
                log(f"[frida] enumerate_processes 异常: {e}")
            time.sleep(0.25)
        log(f"[frida] 枚举了 {n} 个进程，没匹配到 {pkg}（last_err={last_err}）")
        try:
            names = [p.name for p in device.enumerate_processes()][:30]
            log(f"[frida] 进程样本: {names}")
        except Exception:
            pass
        return None

    if mode == "attach":
        # 先确认当前没有残留进程，再拉起（monkey 是异步的，会立刻返回）
        subprocess.run(["adb", "shell", "am", "force-stop", pkg],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        time.sleep(1)
        subprocess.run(
            ["adb", "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
        # 直接用 adb pidof 轮询，快并且不受 frida 枚举进程慢的影响
        pid = None
        t0 = time.time()
        while time.time() - t0 < 30:
            try:
                out = subprocess.run(["adb", "shell", "pidof", pkg],
                                     capture_output=True, text=True, timeout=8).stdout.strip()
                if out:
                    pid = int(out.split()[0])
                    break
            except Exception as e:
                log(f"[frida] pidof 异常: {e}")
            time.sleep(0.4)
        if pid is None:
            log("[frida] pidof 30 秒没拿到 pid，最后再试枚举")
            pid = find_pid(timeout=6)
        if pid is None:
            log("[frida] attach: 没找到运行中的进程")
            return 5
        log(f"[frida] attach pid={pid}")
        session = device.attach(pid)
    else:
        pid = None
        for i in range(1, 8):
            try:
                pid = device.spawn([pkg])
                break
            except Exception as e:
                log(f"[frida] spawn 第 {i} 次失败: {e}")
                time.sleep(3)
        if pid is None:
            log("[frida] spawn 失败")
            return 4
        log(f"[frida] spawned pid={pid}")
        session = device.attach(pid)

    def on_message(message, data):
        try:
            log("[frida-msg] " + json.dumps(message, ensure_ascii=False))
        except Exception:
            log("[frida-msg] " + str(message))

    script = session.create_script(src)
    script.on("message", on_message)
    script.load()
    log("[frida] script loaded")
    if mode != "attach":
        device.resume(pid)

    try:
        time.sleep(duration)
    finally:
        try:
            session.detach()
        except Exception:
            pass
    log("[frida] done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
