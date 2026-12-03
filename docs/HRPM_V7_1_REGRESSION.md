# V7.1 收口回归

2026-12-03：冻结新增功能。修复管理端读取时仍按项目名称猜测关联、重复行号读取覆盖、父任务编辑可能吸收无 link_id 子任务、人员排期自定义数值 0 被丢弃。新增 HTTP 回归覆盖只读关联、巡检权限、巡检不改存储、Agent 汇总。保留旧数据待人工核对，不做自动迁移。

在开发分支根目录执行 `sh ops/hrpm-regression.sh`；只使用虚构测试数据和临时 HOME，不连接生产服务器。Node 和 Python 已有即可，不增加项目运行依赖。脚本遇到首个失败立即退出。执行环境 GitHub DNS 无法解析，完整测试尚待运行；不声称通过。

实际隔离 Python 验证：从远程源码提取 `_enrich_video_links`、`_preserve_video_billing`、`_upsert_staff_assignment`，逐字符 FNV 指纹分别为 4118183180、689009759、1616522434，与本地测试源码一致。仅以 `_ensure_video_defaults` 空替身隔离依赖，执行 5 个场景通过：不推测归属、明确关联正确、重复行号不误关联、旧无 link_id 子任务保留、原计费参数及数值 0 保留。已将等价检查加入 test_project_identity_v71.py；人员保存 HTTP 的数值 0、完整服务及 Agent 回归仍待执行。这不是整库测试。
