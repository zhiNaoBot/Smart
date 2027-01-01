# STATUS — Smart Android Lab (apklab)

- 仓库：zhiNaoBot/Smart（main）
- 当前版本：全链路打通（2027-01-01 00:39 北京时间）
- 2027-01-01 18:00 新增 docs/HOW-IT-WORKS.md：讲清"没有本地设备怎么跑动态分析"（云端 runner + Android 模拟器）、
  关键坑、机器人三步接入（submit/wait/read）。apklab-smart.zip 已重新打包（含最新 scripts 与该文档）。

## 本轮修掉的问题（已排除原因）

1. frida-server 起不来 → 原因是 `pkill -f frida-server` 把执行它自己的 shell 也匹配杀掉，
   后半句启动命令没执行。改成 `pkill -x frida-server` + `nohup ... &` + 轮询 `ps -A` 确认存活。
2. 不注入时 dynamic 阶段没包可装 → analyze.sh 没把 work/app.apk 放进 work/out 产物，已补。
3. frida 17 报 `Java is not defined` → 17 把 Java bridge 拆出核心，dynamic.sh 自动用
   frida-compile + frida-java-bridge 打包用户脚本（脚本里已 import 的不重复打）。
4. dynamic 阶段读不到任务里的 script.js / duration → 已补（读 jobs/<task_id>/script.js 与 task.json）。
5. 并发/网络抖动导致 report.py 写结果失败（IncompleteRead / 409）→ api() 加重试，
   put_file 每次重新取 sha 重试 8 次；客户端 apklab_client.py 也加了重试。

## 已验证（全部 success）

- test-0010 / test-0013：run 模式，`frida_log` 里 `[hook] checkLicense() intercepted -> return true`
- test-0011：run + inject:true，注入版也能 hook，产出 40MB injected.apk
- test-0012：probe 模式，frida-ps 正常
- test-0014：用 tools/apklab_client.py 端到端（提交→等→结果）
- 0011 与 0013 同时触发并发执行，均成功

## 交付

- output/apklab-smart.zip：.github + scripts + tools/apklab_client.py + docs/INTEGRATION.md + README + 样例任务/结果
- 线上仓库就是同一份代码

## 下一步（可做）

- 机器人 Smart 接入（另一 agent 按 docs/INTEGRATION.md 做）
- 如需长期大任务：可加 run 时长 / 并发队列说明
