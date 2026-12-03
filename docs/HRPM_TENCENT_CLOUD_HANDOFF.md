# HRPM V5.2 腾讯云 Agent 接手说明（开发联调版，非生产发布版）

## 目标及优先级
保留原有效业务能力，删除无意义重复操作；管理员只处理决策和异常，员工自行确认、完成和反馈，Agent 负责通知、检查、汇总。计费仍按每条排期分别计算，半天/全天独立费率，不更改现有设备费率和成本锁定。主分支及生产数据均未修改。

## 当前交付
- 正式源码：source/hrpm/code/server.py、video_schedule_dashboard.html、hrpm_task_confirmation.py、video_schedule_parser.py。
- 员工确认、可选开始、完成、异常提交、异常处理；按本人身份/版本校验，管理员不能代完成。实质性任务变更重置确认和执行状态，费用变更不重置。反馈历史保留在同一 JSON 的 task_feedback_events；旧版本的异常留在历史中，当前界面不显示历史异常。
- 管理端按人员、项目、今明待确认、执行状态汇总。按 month+row 识别已关联项目，未关联项目不猜测；暂不自动覆盖原四项安排/接收标志。
- 预览 preview/workbench.html 使用虚构数据、可选角色、本地浏览器存储，非真实鉴权或跨设备同步。员工/管理原预览仍独立，尚未合并八模块和正式双端权限 UI。

## 云端第一步：只在独立测试环境联调
1. 拉取开发分支 ui/hrpm-redesign，记录当前部署版本、服务进程、实际文件位置、依赖、反向代理和备份方式；不要直接覆盖正在运行的综合 CRM 服务。
2. 新建独立测试目录、系统用户或容器，用虚构/脱敏数据验证，不接生产企业微信私聊。先运行以下命令（Python 3.9+；建议使用原部署 Python 版本）：

```bash
git clone --branch ui/hrpm-redesign --single-branch https://github.com/raynacocobobobo-arch/HRPM-Video-Operations.git hrpm-stage
cd hrpm-stage/source/hrpm/code
python3 -m py_compile server.py hrpm_task_confirmation.py video_schedule_parser.py test_confirmation.py test_feedback.py test_hrpm_http.py
python3 test_confirmation.py
python3 test_feedback.py
python3 test_hrpm_http.py
```

test_hrpm_http.py 复制源码到临时目录、使用临时 HOME、虚构会话和空 expense_flow 替身，仅绑定 127.0.0.1 随机端口。不能代替完整综合服务联调，不使用生产数据。该脚本本轮编写但未在完整远程服务器源码上实际执行；如报错，先修正并重新运行，不跳过。

3. 原 server.py 是 CRM/EOS/HRPM/石化/采一/采四等综合服务，导入原环境的 expense_flow（仓库未提供）。原 HTML 实际读取位置为 ~/.hermes/crm/video-dept/video_schedule_dashboard.html，原数据位于同目录 video_schedule_data.json；需以云端实际服务配置为准。测试环境应替换 HOME/数据路径、单独端口与会话，不覆盖其他系统。不把仓库中的源码直接当作整套独立生产应用。
4. 使用真实部署依赖与脱敏完整数据逐项测试原有28个 HRPM 路由，以及新增确认、反馈、Agent 接口；覆盖主子任务、跨月、批量排期、复制、设备及午休、计费锁定、导入导出、外部接单、电脑及手机。检查原有其他平台未受影响。

## Agent 对接契约（只读第一阶段）
GET /api/video-schedule/agent-workbench
Authorization: Bearer <独立服务密钥>
- 在服务器服务环境中私下设置 HRPM_AGENT_READ_TOKEN，至少32字符，建议随机生成32字节以上；不写进 GitHub、HTML、聊天或日志。默认禁用；通过私有网络/loopback 或 HTTPS 访问，反代应限制来源。403等权限处理以实际响应为准。
- 无有效配置返回503，密钥不匹配401，旧任务尚未初始化409（管理员先进入工作台核对）。返回 schema_version=1、today、tasks、summary、execution。
- tasks：task_id、revision、month、employee、date、time、kind、project_row、project_no、project_name、subtask、content、confirmed_at、execution_status、started_at、completed_at、issue_open、issue_at。无结构化费用和异常说明原文；仍需避免把自由文本中的敏感业务内容转发给无权人员。
- schema_version 1 仅为当前快照读取契约。Agent 当前不能通过该密钥确认、完成、修改、发布或取消任务。员工操作需要本人会话，管理员指令写入仍待专门授权接口。
- Agent 复用企业微信员工映射。按 task_id+revision+收件人+通知类型去重，状态已确认/完成后停止对应催办。每天摘要、今明待确认、异常汇总可先做只读试运行。先做 dry-run 输出，不发真实消息；管理员确认后，逐个测试账号开启通知。当前快照没有可靠取消/变更事件流，不能仅凭任务消失判断取消；完整通知事件队列、回执、自动重试与指令写入待实现。

## 阶段验收及上线门槛
- 单元测试：确认9组、汇总7组、反馈16组本轮实际通过；GitHub 模块和反馈测试哈希与本地已测文件一致。前端全部内联 JS 语法及模拟DOM反馈渲染通过。完整 HTTP 脚本待云端运行，浏览器全流程回归未完成。
- 正式员工/管理员路由与敏感字段白名单、原14页面归并八模块、手机触摸等价操作、跨月稳定项目标识、完整模拟联动、历史反馈可视化、异常/取消事件、Agent 授权写入、事务与多进程一致性仍待完成。Agent 不应直接编辑 JSON。
- 旧记录首次初始化全部未来任务视为待确认：启用通知前必须管理员核对，避免对历史任务群发。近期未完成任务暂保留7天，未处理异常继续显示；任务变更后当前异常清除、历史记录保留，后续补历史处理入口。
- 原有历史凭据仍需轮换及清理，仓库不得承载生产身份、密钥、企业微信映射、业务数据。上线前备份服务代码、配置和所有关联数据，安排短维护窗口；先测试、再小范围试用，最后确认上线。回退应同时评估新确认/反馈数据的保留，禁止用旧快照盲目覆盖新生产记录。

## 给云端 Agent 的任务
读取此文档、docs/HRPM_AGENT_INTEGRATION.md、fixes/HRPM_SECOND_FUNCTION_AUDIT.md 和当前开发分支全部 HRPM 源码；先执行隔离验证并给出测试报告、缺口、修改清单和正式部署方案，逐步完成剩余开发。不得直接上线或向真实员工发送通知；待管理员明确批准后才开放生产。不要反复询问明确的技术选择；仅在业务规则、权限和通知策略确实不明时提出具体建议及需要确认的选项。
