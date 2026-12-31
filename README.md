# Smart Android Lab (apklab)

在 GitHub Actions 的免费公共 runner 上跑 Android 动态分析：起一台 x86_64 Android 30 模拟器 + frida-server，
可以静态解包、注入 frida-gadget 重签名、跑 frida 脚本抓输出。免费、可并发（每个 task_id 一次 run）。

仓库：`zhiNaoBot/Smart`　分支：`main`　工作流：`.github/workflows/apklab.yml`

---

## 机器人怎么调（全部是 GitHub REST API）

鉴权头：
```
Authorization: Bearer <PAT>
Accept: application/vnd.github+json
```
PAT 需要有 `repo` + `workflow` 权限。**不要把 PAT 写进代码**，放机器人配置/环境变量里。

### 1) 写任务描述

`PUT /repos/zhiNaoBot/Smart/contents/jobs/{task_id}/task.json`

```json
{
  "mode": "run",          // static | inject | run | probe
  "package": "com.xxx.yyy",   // 可省，会自动从 APK 读
  "inject": false,        // run 模式下是否用注入版（默认 false）
  "duration": 25,         // 动态跑多久（秒）
  "launch": true,         // 动态时是否 spawn 启动
  "apk_url": ""           // 可选：外部 APK 链接（不用传 apk 文件时）
}
```

body（注意 content 是 base64）：
```json
{"message": "task", "branch": "main", "content": "<base64(task.json)>"}
```

task_id 规则：3~40 位 小写字母/数字/横线，例如 `t-20261231-a1b2`

### 2) 传 APK（二选一）

- **小文件（≤ 50MB）**：`PUT .../contents/jobs/{task_id}/apk`，content = APK 的 base64
- **大文件**：把 APK 放到能公网访问的 URL，task.json 里填 `"apk_url": "https://..."`
  （也支持 `jobs/{task_id}/apk_url.txt` 放一行 URL）

### 3) 触发

`POST /repos/zhiNaoBot/Smart/actions/workflows/apklab.yml/dispatches`

```json
{"ref": "main", "inputs": {"task_id": "t-20261231-a1b2", "mode": "auto"}}
```

`mode` 可以留 `auto`，由 task.json 里的 `mode` 决定。

### 4) 轮询结果

`GET /repos/zhiNaoBot/Smart/contents/results/{task_id}.json`

返回内容 base64 解码后是 JSON：

```json
{
  "task_id": "...",
  "stage": "analyze | dynamic",
  "static": { "package": "...", "version": "", "sdk": [], "permissions": [], "application_class": "",
              "activities": [], "services": [], "native_libs": [], "class_count": 0,
              "classes_sample": [], "keyword_hits": {}, "urls": [], "certs": "" },
  "inject": { "injected": true, "frida_version": "16.x.y", "abis": [...] },
  "dynamic": { "installed": true, "frida_ran": true, "frida_log": "...", "frida_ps": "..." },
  "downloads": ["injected.apk", "frida.log", "static.json", "dynamic.json"],
  "run_url": "https://github.com/zhiNaoBot/Smart/actions/runs/<id>",
  "updated_at": "2026-12-31T15:50:00Z"
}
```

- 文件没出现 = 还在跑（或者 task_id 写错）。
- 同时看 `run_url` 的 run 状态判断是不是失败了。

### 5) 取产物

`GET /repos/zhiNaoBot/Smart/contents/results/{task_id}/injected.apk`
（`Accept: application/vnd.github.raw` 可以直接拿二进制，或者 base64 解码 `content`）

其他：`results/{task_id}/static.json`、`dynamic.json`、`frida.log`

---

## 模式说明

| mode | 做什么 | 大约耗时 |
|---|---|---|
| `static` | apktool 解包、包名/版本/权限/签名/Activity/Service/so/类名/关键字命中 | 1~2 分钟 |
| `inject` | static + frida-gadget 注入 + 重签名，产出 `injected.apk`（免 root 可装） | 2~3 分钟 |
| `run` | static + 起模拟器，adb root → frida-server → 装 APK → spawn 跑 frida 脚本 → 抓 logcat | 6~10 分钟 |
| `probe` | 只起模拟器验证 frida 环境（自检用） | 4~6 分钟 |

`run` 模式里 frida 脚本来自 `jobs/{task_id}/script.js`（没有就用默认探测脚本：打印 Java bridge 和 loaded classes）。

---

## 限制 / 注意

- 仓库是 **public**，放进去的 APK、脚本、结果所有人可见。要保密可以把仓库改私有（免费额度 2000 分钟/月），或任务跑完自己删。
- 每次 run 最长 6 小时（GitHub 上限），动态部分我们只跑 `duration` 秒（默认 25）。
- GitHub 免费公开仓库的并发上限是 20 个 job —— 多用户同时用就并发多个 task_id。
- 模拟器是 x86_64 API 30（google_apis，可 adb root）。
