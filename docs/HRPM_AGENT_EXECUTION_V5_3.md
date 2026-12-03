# HRPM V5.3：主开发者与云端执行 Agent 的分工（优先于旧交接文档中让云端自行设计的要求）
目标：本项目的架构、权限、数据模型、前后端和自动化核心逻辑由主开发统一提供。腾讯云 Agent 仅检查实际环境、补真实渠道适配、运行固定验收步骤及报告问题；不得自行重写业务规则。未明确批准不得部署生产、发送真实企业微信消息或修改线上数据。

## 本轮已经编写的代码
source/hrpm/code/hrpm_agent_runner.py：纯 Python 标准库，无第三方依赖。使用 V5.2 的 agent-workbench GET；支持 daily（今日任务摘要）、urgent（今明待确认）、manager（管理异常摘要）。按收件人合并消息，默认仅 dry-run。员工文本不含项目名称、自由文本、内部备注或结构化费用，只包括日期/时间/类型/项目编号及统一登录链接。已确认任务从 urgent 中排除；completed 从员工提醒排除。管理员摘要仅统计数字。历史未确认任务或取消事件不推断、不自动发。
SQLite 去重键含通知类型、收件人、业务日期、任务 ID/版本；管理摘要每天一次。发送前重新读取并筛选。单个任务同日同类同版本只尝试一次；版本变化可重新提示；daily 与 urgent 是不同通知类型。外部渠道不保证 exactly-once，最后一次读与发送之间仍存在竞争窗口。发送失败或不确定标为 unknown，崩溃可能留下 claimed；两者不自动重发，管理员核对渠道后处理。SQLite 不作为 HRPM 数据源。
真实发送需 --send、HRPM_ENABLE_SEND=YES、显式收件人 --allow、--ledger、--adapter 全部满足，且数据来自实时 API。无任何默认发送器。密钥及映射在云端私下配置。
测试：test_agent_runner.py 6 个 unittest 已在本地真实运行通过；代码与 Git blob SHA 完全一致。未连接腾讯云或企业微信，未验证实际 HTTP/真实适配器。前一版全站 HTTP 脚本仍待执行。

## 云端固定执行顺序
阶段 A：只读环境盘点
1. 找到实际运行服务的 PID、启动方式、Python 版本、代码目录、配置和数据目录，记录文件哈希；只输出路径和版本，不输出密钥、员工联系方式或真实任务。
2. 检查原综合 CRM 服务的 expense_flow 依赖及反代。不要将脱敏仓库 server.py 直接覆盖云端完整综合服务。生产数据不传 GitHub。
3. 将指定开发分支拉取到独立目录，保持生产不变。检查当前提交。运行：
```bash
git clone --branch ui/hrpm-redesign --single-branch https://github.com/raynacocobobobo-arch/HRPM-Video-Operations.git hrpm-stage
cd hrpm-stage/source/hrpm/code
python3 -m py_compile server.py hrpm_task_confirmation.py hrpm_agent_runner.py
python3 test_confirmation.py
python3 test_feedback.py
python3 -m unittest -v test_agent_runner
python3 test_hrpm_http.py
```
如失败，记录完整脱敏报错、命令、版本和复现步骤，不跳过，不为通过测试改断言。

阶段 B：通知联调（只在独立环境）
1. 按 docs/HRPM_TENCENT_CLOUD_HANDOFF.md 建立隔离测试服务及样本，验证账号和数据路径。
2. 使用私有环境变量 HRPM_AGENT_READ_TOKEN；登录测试管理端初始化任务 ID，核对未来任务。若接口返回 409 不跳过初始化。
3. 先 dry-run（下列 URL 是示意，以隔离服务实际地址替换）：
```bash
python3 hrpm_agent_runner.py --base-url http://127.0.0.1:18765 --mode urgent --link https://hrpm.example.test/video-schedule
```
4. 只允许编写一个私有适配器，接口必须为 send_text(recipient, text, delivery_id) -> bool。recipient 是 HRPM 员工名，必须通过现有企业微信映射精确匹配唯一收件人；未知/冲突即停止，不猜测。调用现有发送方法；仅明确确认渠道接收后返回 True。异常或不确定抛异常或 False，不在适配器内部盲目重试。适配器和映射不得入公开仓库。不要编造现有 Agent 发送函数名或 shell 命令。
5. 使用假发送器及测试账号验证重复调用、确认后停止、任务改动、未知员工、发送失败、权限隔离。实际企业微信发送需管理员另行批准；批准后仅对明确允许测试的账号发送。真实运行命令需增加 --send --allow <批准的测试账号> --ledger <私有SQLite绝对路径> --adapter <私有适配器绝对路径>，并在受控进程环境设置 HRPM_ENABLE_SEND=YES。定时计划初始建议 daily 08:30、urgent 16:00、manager 18:00（公司时区、工作日规则待确认）；此为建议，不得擅自启用 cron。

阶段 C：只提交报告
返回源码 commit、实际测试通过/失败数、路径与依赖缺口、适配器接口是否匹配、脱敏 dry-run 示例、拟部署及回退方式。明确哪些未验证。任何涉及业务规则或架构的修改先回传给主开发者。未经批准不部署。

## 主开发继续完成的代码任务（不可让执行 Agent 自由发挥）
P0 正式双端角色分流及公开字段白名单，明确 employee/account 稳定映射；检查原有读取与写入路径、拒绝员工越权及 client 访问内部排期。验收：实际不同身份访问和所有相关 API 检查。
P1 八模块导航和统一编辑器；保留跨月、主子任务、按人/按日、四项拍摄后期安排接收、工时/计费、导入导出和外部平台功能；移除重复入口，补移动触摸操作。验收：原功能矩阵逐项通过，电脑和手机浏览器回归。
P2 统一模拟后端及完整数据（多月、同名项目、子任务、关联 ID、设备/费率、冲突、异常），双端共用后端；验证员工确认/完成与管理汇总实时一致，历史数据及成本不破坏。
P3 稳定跨月项目身份与事务方案；增加可靠发布/变更/取消事件及授权管理指令。Agent 写入只能通过独立受限接口，有幂等键、冲突检测和审计；未实现前禁止用 Agent 直接写 JSON。
P4 上线前集成测试与备份回退演练。通过全量业务回归、小范围通知试验、管理员审批才允许生产。
上述阶段按顺序交付，不能凭代码存在或静态预览宣布生产完成。每条排期独立计费、半天全天独立费率、费用锁定及员工本人确认是冻结业务规则。
