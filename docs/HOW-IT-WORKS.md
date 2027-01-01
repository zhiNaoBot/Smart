# 没有本地安卓设备，动态分析/破解是怎么跑的

## 一句话结论

设备不是我的，也不是什么特殊硬件——**每来一个任务，就在 GitHub 的云端 Linux 虚拟机里现开一台
Android 模拟器（AVD），跑完即销毁。**

"动态破解要设备"这句话本身没错：要让程序真跑起来、要让校验函数真被调用、要用 frida 改它的返回值，
必须有一台真的 Android 系统在运行。区别只在于：**这台设备是临时的、云端的、免费的，不需要你买手机。**

---

## 一、为什么"动态"一定要一台 Android

| 方式 | 做什么 | 要设备吗 |
|---|---|---|
| 静态分析 | apktool 解包、读 smali、找类名/字符串/URL/权限/签名 | 不用 |
| 动态分析 | 让 App 真跑起来：frida attach 到进程，hook 方法、改返回值、抓调用、看日志 | **要** |
| 注入免 root 版 | 把 frida-gadget 塞进 APK 并重签名，装上后双击就能被 hook | 只在"验证"时要 |

frida 的原理是 ptrace 注入目标进程、在 ART 里替换方法。这只能在有内核、有 binder、
有 Android 运行时的环境里做，Linux 桌面上直接跑不了 APK。所以设备这一环没法绕，只能解决"设备从哪来"。

---

## 二、设备从哪来：GitHub Actions 的免费 runner

每一步任务都是 `.github/workflows/apklab.yml` 里的一个 job：

```
workflow_dispatch (task_id)
        │
        ├── job analyze  (ubuntu-latest)
        │     apktool 解包 → 包名/权限/Activity/so/类名/关键字/URL
        │     需要注入时：塞 frida-gadget → 重签名 → 产出 injected.apk
        │
        └── job dynamic  (ubuntu-latest，需要时)
              reactivecircus/android-emulator-runner@v2
                . 用 sdkmanager 下载 system image: android-30 / google_apis / x86_64
                . avdmanager 建 AVD (pixel_2 profile)
                . emulator -no-window -gpu swiftshader_indirect -no-snapshot \
                    -memory 2048 -partition-size 4096   (KVM 加速)
                . adb wait-for-device，等 sys.boot_completed=1
                . adb root                       ← google_apis 镜像允许 adbd 以 root 跑
                . 推 frida-server（版本必须和 pip 装的 frida 严格一致）
                . adb install app.apk
                . frida Python API: spawn → attach → create_script(js) → load → resume
                . 跑 duration 秒（默认 25~30）
                . adb logcat -d  →  logcat.txt
                · 同时后台 adb exec-out screencap 截 8 张图 → screen*.png
                . 写 results/<task_id>.json 回仓库，产物写 results/<task_id>/
```

**这几台机器就是"设备"**：

- GitHub 的 `ubuntu-latest` runner 是 4 vCPU / 16GB 内存的 Linux VM，**带 /dev/kvm**，
  所以模拟器是硬件虚拟化跑起来的，不是纯软件模拟（启动 1~2 分钟，可用）。
- 每个 task_id 触发一次独立 run → 就是一台独立设备。**多个用户同时来 = 多个 run 并发**，
  公开仓库免费额度下并发上限 20 个 job，排队自动调度，不用自己买机器。
- 跑完虚拟机连带模拟器一起销毁，不留状态。

---

## 三、关键细节（踩过的坑，全都写在脚本里了）

1. **frida 版本必须对齐。**
   `pip install frida` 装的是 17.x，frida-server 也必须下载同版本的
   `frida-server-<版本>-android-x86_64.xz`。版本错一个号 → attach 报错 / 找不到进程。
   脚本里是：先 `python3 -c "import frida;print(frida.__version__)"` 拿版本，再拼下载 URL。

2. **不能用 `pkill -f frida-server`。**
   那条命令行本身也含 "frida-server" 字样，`-f` 会把执行它的那个 shell 一起匹配杀掉，
   后面的启动命令根本不会执行。改成 `pkill -x frida-server`（精确匹配进程名）+ `nohup ... &`
   + 循环 `ps -A | grep frida` 确认起活了。

3. **frida 17 把 Java bridge 拆出了核心。**
   裸写 `Java.perform(...)` 会报 `Java is not defined`。
   工作流里用 `frida-compile` + `frida-java-bridge` 自动把桥打进用户脚本，
   所以任务里的 `script.js` 还能按老写法写 `Java.use("com.xxx.MainActivity")`。

4. **`adb root` 之后 frida 才能 spawn。**
   不 root 的话是 jailed 模式，`device.spawn()` 会抛 `NotSupportedError`。
   google_apis 镜像支持 `adb root`（google_play 镜像不行，所以选 google_apis）。

5. **纯 arm64 的包要开 ARM 翻译层。**
   模拟器是 x86_64，只有 arm64 的 `libxxx.so` 的包需要 NDK 翻译
   （启动参数 `-prop ro.dalvik.vm.native.bridge=libndk_translation.so` 等）。
   没开时会出现 `UnsatisfiedLinkError: dlopen failed: library "libmain.so" not found`。
   这是 last-mile 的坑，不是"没设备"。

6. **反模拟器 / 反 frida / 加固壳。**
   有的 App 会检测 root/模拟器/frida（`ro.debuggable`、`/system/bin/su`、frida 端口、maps 扫描）。
   解法：在 frida 脚本里 hook 掉这些检测函数，或者用 `inject` 模式的 gadget（免 frida-server）。
   加固壳（360/梆梆等）在模拟器里可能直接闪退。

7. **并发写结果冲突。**
   多个 run 同时回写仓库会 409；report.py 的 API 调用加了重试（每次重新取 sha）。
   task_id 必须唯一（`t-<日期>-<随机6位>`）。

---

## 四、机器人怎么接（Smart 机器人侧）

### 需要的只有两样
- 仓库：`zhiNaoBot/Smart`（public，main 分支）
- 一个 GitHub PAT（权限 `repo` + `workflow`），放在机器人环境变量 `APKLAB_TOKEN`，**别写死在代码里**

### 接入三步

```
1. 把 tools/apklab_client.py 拷到机器人项目里
2. export APKLAB_TOKEN=ghp_xxx
3. 调 submit → wait → 读结果
```

```python
import apklab_client as lab

# ① 提交（自己传 APK + frida 脚本 + 参数）
lab.submit(
    task_id="t-20270101-a1b2",
    apk="/path/app.apk",          # ≤50MB；更大的用 apk_url=
    script=open("hook.js").read(), # frida 脚本（老写法即可）
    mode="run",                    # static | inject | run | probe
    duration=30,
    inject=False,
)

# ② 等（默认 15 秒轮询，最多 15 分钟）
res = lab.wait("t-20270101-a1b2")

# ③ 取用
print(res["static"]["package"])        # 包名
print(res["dynamic"]["installed"])     # 装上了吗
print(res["dynamic"]["frida_ran"])     # 脚本加载成功了吗
print(res["dynamic"]["frida_log"])     # 脚本 console.log 的全部输出
lab.download("t-20270101-a1b2", "injected.apk", "/tmp/injected.apk")
```

**机器人上的模型要怎么"智能"？** 标准闭环就三步：

1. 先 `mode="static"` 跑一遍拿到 JSON（类名样本、关键字命中、Activity、so 列表）
2. 把这份 JSON 喂给机器人自己的模型 → 让它写出 frida hook 脚本
   （比如先从 `keyword_hits` 里找 `checkLicense / verify / isVip`，再看 `classes_sample` 定类名）
3. `mode="run"` 把脚本跑出来，看 `frida_log` 里的 `[hook] ... intercepted -> return true`；
   没命中就把它当反馈再改脚本再跑

### 如果不想用 Python 客户端（纯 HTTP 也行）

| 步 | 接口 |
|---|---|
| 传脚本/APK/任务 | `PUT /repos/zhiNaoBot/Smart/contents/jobs/{task_id}/{script.js\|apk\|task.json}`（body: `{message, branch, content: base64}`） |
| 触发 | `POST /repos/zhiNaoBot/Smart/actions/workflows/apklab.yml/dispatches` → `{"ref":"main","inputs":{"task_id":"...","mode":"auto"}}` |
| 轮询 | `GET /repos/zhiNaoBot/Smart/contents/results/{task_id}.json`（base64 解出来就是结果 JSON） |
| 取产物 | `GET .../contents/results/{task_id}/{injected.apk\|frida.log\|...}` |
| 看 run 状态 | `GET /repos/zhiNaoBot/Smart/actions/runs?per_page=5` |

`task.json` 字段：`{"mode":"run","duration":30,"inject":false,"package":"com.xxx","apk_url":""}`
`mode` 传 `auto` 时由 task.json 里的 `mode` 决定。

---

## 五、结果怎么看

```
results/<task_id>.json     ← 总结果（static + dynamic）
results/<task_id>/         ← 原始文件：frida.log、logcat.txt、screen1..8.png、
                             static.json、dynamic.json、ui_1.xml、injected.apk
```

`dynamic.frida_log` 里能看到脚本自己 `console.log` 的内容：

```
[frida] spawned pid=4424
[frida] script loaded
[hook] checkLicense() intercepted -> return true
```

判成功就看三个字段：`installed`、`frida_ran`、`frida_log` 里有没有你打的日志行。

---

## 六、限制（说实话）

- **仓库是 public**：传的 APK、脚本、结果别人能看到。要保密就改私有
  （免费 2000 分钟/月），或者任务跑完把 `jobs/<id>`、`results/<id>` 删掉。
- **一次 run 5~8 分钟**（启模拟器占大头）。机器人那边要给用户"排队中/处理中"的提示。
- **并发 20 个 job**（公开仓库）。再多就排队，自动等。
- **x86_64 API 30 模拟器**：x86_64 so 的包直接跑；纯 arm64 包靠 NDK 翻译（慢）；
  反模拟器/强加固壳可能跑不起来。
- **模拟器不是真手机**：没有真实 GPU、传感器、SIM，游戏类/要硬件特征的 App 可能不行。
- GitHub Actions 单 job 上限 6 小时；动态默认只跑 25~30 秒，任务里 `duration` 可调。
