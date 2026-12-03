# V8：现有 Agent 最小可用能力（开发验证版）

以 HRPM_LEAN_ROADMAP.md 为范围约束。复用已有 agent-workbench 和 hrpm_agent_runner.py；只补只读查询模式，不另建后台、数据库、事件队列、自动写入或权限系统。

## 日常使用
在实际云端配置 HRPM_AGENT_READ_TOKEN（私下设置，不打印）；BASE 为已验证隔离服务地址，LINK 为员工登录网址。以下是命令模板，不代表生产地址：
```sh
python3 hrpm_agent_runner.py --base-url "$BASE" --mode query
python3 hrpm_agent_runner.py --base-url "$BASE" --mode query --date 2026-12-04 --employee "测试员工"
python3 hrpm_agent_runner.py --base-url "$BASE" --mode query --project-no "DEMO-001"
python3 hrpm_agent_runner.py --base-url "$BASE" --mode daily --link "$LINK"
python3 hrpm_agent_runner.py --base-url "$BASE" --mode urgent --link "$LINK"
python3 hrpm_agent_runner.py --base-url "$BASE" --mode manager --link "$LINK" --manager "测试管理员"
```

查询默认业务当天，可按日期、精确人员、精确项目编号筛选；项目编号为字符串。查询只输出任务标识、版本、人员、日期、时间、类型、项目编号/名称、子任务和状态，不输出自由文本或费用。该接口是工作台快照，不是完整历史排期；无任务不能推断空闲，也不能据此自动安排人员。用户自然语言由已有 Agent 转成上述固定参数，禁止执行未授权 shell 命令或写业务数据。提醒仍默认 dry-run；真实发送沿用 V5.3 的白名单、私有适配器、发送去重，不启用新 cron。

## 最小验收
运行 sh ops/hrpm-regression.sh。新增查询默认日期/精确筛选、只读、不泄漏自由文本、CLI 查询拒绝发送、提醒保留项目编号测试。现有通知机制已具备确认后停止提醒、版本更新再提醒、渠道不确定不自动重发。
下一步在隔离腾讯云环境使用真实现有 Agent/企业微信适配器做 dry-run；未经用户另行批准不部署、不发送。自然语言实际接入、真实渠道、真实浏览器及生产验收仍未完成。若需要变更排期，Agent 仅提出明确建议，管理员在现有页面确认操作。不要将旧 V5 文档中的拟议复杂方案当作本次开发范围。
