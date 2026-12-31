# Smart 机器人接入 apklab 对接说明

这份是给负责改 Smart 机器人的那边看的——把 APK 动态分析/注入能力接到 bot 里，就照下面做。

## 一、它是什么

`zhiNaoBot/Smart` 仓库里跑着一套 GitHub Actions 流水线（`apklab.yml`）。机器人每收到一个分析任务：

1. 把 APK + frida 脚本 + 任务参数写进仓库 `jobs/<task_id>/`
2. 触发 workflow
3. GitHub 的免费公共 runner 起一台 Android 30 模拟器（adb root），跑 frida-server，
   自动装包 → spawn → 加载脚本 → 回传脚本日志
4. 结果写回 `results/<task_id>.json` 和 `results/<task_id>/`，机器人轮询拿结果

免费、能多用户并发（每个 task_id 一次独立 run，公开仓库并发 20 个 job）。

## 二、需要的东西

- 仓库：`zhiNaoBot/Smart`（public，分支 `main`）
- Token：GitHub PAT，权限 `repo` + `workflow`。（申请：GitHub → Settings → Developer settings → Personal access tokens）
  放到机器人的环境变量 `APKLAB_TOKEN`，**不要写死在代码里**。
- 客户端文件：`tools/apklab_client.py`（零第三方依赖，纯 urllib）——直接拷进机器人项目里用。

## 三、机器人侧怎么调（推荐：用客户端）

```python
import apklab_client as lab   # 从 tools/apklab_client.py 拷过来

# 1) 提交任务（会做：上传 script.js → 上传 apk → 写 task.json → 触发 workflow）
lab.submit(
    task_id="t-20261231-a1b2",   # 3~40 位 小写字母/数字/横线，全局唯一，别重复用
    apk="/path/to/app.apk",      # 本地 APK（≤50MB）
    script=open("hook.js").read(),
    mode="run",                  # static | inject | run | probe
    duration=25,                 # 动态跑几秒
    inject=False,                # run 时是否用 frida-gadget 注入版
)

# 2) 等结果（默认轮询 15 秒一次，最多 15 分钟）
res = lab.wait("t-20261231-a1b2")

# 3) 取用
print(res["dynamic"]["frida_log"])          # frida 脚本输出
print(res["dynamic"]["frida_ran"])          # 脚本是否真的 load 成功
print(res["static"]["package"])             # 包名
# 下载产物（注入版 APK、frida.log 等）
lab.download("t-20261231-a1b2", "injected.apk", "/tmp/injected.apk")
```

也可以直接命令行：

```bash
export APKLAB_TOKEN=ghp_xxx
python3 tools/apklab_client.py run t-20261231-a1b2 \
    --apk app.apk --script hook.js --mode run --duration 25 --package com.xxx.yyy
```

## 四、四种模式

| mode | 做什么 | 耗时 |
|---|---|---|
| `static` | apktool 解包：包名/版本/权限/签名/Activity/Service/so/类名/关键字命中/包内 URL | 1~2 分钟 |
| `inject` | static + 注入 frida-gadget + 重签名，产出 `injected.apk`（免 root 装着就能连，不用 frida-server） | 2~3 分钟 |
| `run` | static + 起模拟器（adb root）+ frida-server + 装 APK + spawn 跑脚本 + logcat | 5~8 分钟 |
| `probe` | 只起模拟器验证 frida 环境（自检） | 4~6 分钟 |

## 五、结果 JSON 结构（`results/<task_id>.json`）

```json
{
  "task_id": "t-...",
  "stage": "analyze | dynamic",
  "run_url": "https://github.com/zhiNaoBot/Smart/actions/runs/<id>",
  "updated_at": "2026-12-31T17:21:13Z",
  "static": {
    "package": "com.xxx", "version": "1.0", "sdk": ["30"],
    "permissions": [], "application_class": ".MainActivity",
    "activities": [], "services": [], "receivers": [],
    "launch_activity": ".MainActivity", "native_libs": [],
    "class_count": 1, "classes_sample": [],
    "keyword_hits": {}, "urls": [], "certs": ""
  },
  "inject": {"injected": true, "frida_version": "17.32.3", "abis": ["arm64-v8a","armeabi-v7a","x86_64"], "class": "com.apklab.GadgetApp"},
  "dynamic": {
    "task_id": "t-...", "package": "com.xxx",
    "installed": true,          // 包有没有装上
    "frida_ran": true,          // frida 脚本有没有 load 成功（不是只看跑完）
    "frida_log": "...",         // 脚本 console.log 输出全在这里
    "frida_ps": "..."           // 设备上的进程列表
  },
  "downloads": ["injected.apk", "frida.log", "static.json", "dynamic.json"],
  "files": ["app.apk", "..."],
  "artifact": "apklab-<task_id>-dynamic"
}
```

- `stage == "analyze"`：只有静态结果（static/inject 模式就是这么收尾的）。
- `stage == "dynamic"`：静态 + 动态都齐了，可以交付。
- `results/<task_id>/` 里放具体文件：`injected.apk`、`frida.log`、`static.json`、`dynamic.json`。

## 六、怎么判成功

- `dynamic.installed == true`：APK 装上了
- `dynamic.frida_ran == true`：frida 脚本加载成功
- `dynamic.frida_log` 里能看到脚本自己 `console.log` 打的内容（例如 hook 命中的行）：
  ```
  [frida] script loaded
  [hook] frida attached, installing hooks
  [hook] checkLicense() intercepted -> return true
  ```
- 失败了看 `run_url` 那个 run 的状态；`stage` 停在 `analyze` 而 `run` 挂了 → 大概率 APK 有问题。

## 七、写 frida 脚本要注意

frida 17 把 Java bridge 拆出核心了，裸写 `Java.perform` 会报 `Java is not defined`。
**工作流已经自动帮你把 frida-java-bridge 打包进脚本了**，所以任务里的 `script.js` 直接按老写法写：

```js
Java.perform(function () {
  var M = Java.use("com.example.target.MainActivity");
  M.checkLicense.implementation = function () {
    console.log("[hook] checkLicense -> true");
    return true;
  };
});
```

`console.log("[xxx] ...")` 的内容会原样进 `frida_log`。

## 八、限制与注意

- **仓库是 public**：传进去的 APK、脚本、结果所有人都能看。要保密就把仓库改私有（Actions 免费额度 2000 分钟/月），或者任务跑完把 `jobs/<task_id>`、`results/<task_id>` 删掉。
- 一次 `run` 大约 5~8 分钟（含启模拟器）。机器人上最好给用户一个「排队/处理中」的提示，别让他干等。
- 并发：公开仓库 20 个 job 同时跑；多用户同时来就用不同 task_id 并发，别共用一个 task_id。
- `task_id` 不能重复用：老结果会被新结果覆盖（而且同一个目录的文件内容会冲突）。建议 `t-<日期>-<随机6位>`；
  或者给同一任务换新 id 重跑。
- APK 上传大小：`jobs/<id>/apk` 走 GitHub contents API，**≤50MB 的放文件**；更大的用 `apk_url`（公网可下的 URL），
  写进 task.json 的 `"apk_url": "https://..."`（或 `jobs/<id>/apk_url.txt` 放一行 URL）。
- 结果 JSON 里的 `frida_log` 截断到 20000 字符。
- 模拟器是 x86_64（Android 11 / API 30，google_apis 镜像，可 adb root）。带 x86_64 so 的包能跑；
  只有 arm64 so 的包也能装（模拟器带 arm 转译，慢一些），但换成 `run` 时留意 `installed` / `frida_ran` 两个字段。

## 九、验证过的样例（可直接对照）

- `results/test-0010.json` / `results/test-0013.json` —— `run` 模式：装包 + frida hook `checkLicense()` 成功
- `results/test-0011.json` —— `run` + `inject: true`：gadget 注入版 + hook 成功，含 40MB `injected.apk`
- `results/test-0012.json` —— `probe` 模式：frida-ps 正常列出进程
- `results/test-0014.json` —— 用 `tools/apklab_client.py` 端到端跑出来的结果

## 十、机器人那边出错时的常见排查

| 现象 | 原因 | 怎么办 |
|---|---|---|
| `results/<task_id>.json` 一直不出现 | workflow 还没跑完 / task_id 写错 / dispatch 没成功 | 查 `lab.status(task_id)`，再查 run 列表；重新 dispatch 同 task_id |
| dispatch 返回 422 | task_id 格式不对（只能小写字母数字横线，3~40 位） | 换合法 id |
| `stage` 停在 `analyze`，dynamic 没跑 | analyze 失败了，看 run 日志 | 一般是 APK 下载失败/不是 zip/apktool 解包失败 |
| `installed: false` | APK 装不上（签名/abi/包名） | 看 run 日志里的 adb install 报错 |
| `frida_ran: false` | 脚本没加载成功 | 看 `frida_log`（里面有 traceback）；常见是脚本语法错 |
| `Worker 进程 / 429 / 409` | GitHub API 限流或并发冲突 | 客户端已内置重试；机器人侧轮询别太快（≥10 秒一次） |

---

仓库根目录 `README.md` 有更细的 API 级说明（不依赖客户端文件的手工调用方式）。
