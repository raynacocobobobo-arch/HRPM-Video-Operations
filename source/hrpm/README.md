# HRPM 开发源码（脱敏版）

本目录为开发用源码，非生产部署包。保留 HRPM 原有 API、角色机制、业务逻辑及 JSON 字段；不包含业务数据库或生产凭据。

- code/server.py：Python HTTP 服务，另含其他业务模块，完整运行需原环境依赖（包括 expense_flow）。
- code/video_schedule_dashboard.html：核心 HTML/CSS/JS。
- code/video_schedule_parser.py：Excel 排期解析器。
- data_schema.md：字段说明，不列真实月份、员工名单。

## 安全配置
统一账号登录仍读取本地 users.json、sessions.json；不要上传这些文件。
独立医院登录使用环境变量 HRPM_HOSPITAL_AUTH_USER、HRPM_HOSPITAL_AUTH_PASS，两者都非空时才可验证，未配置即拒绝登录。历史遗留的 AUTH、VIDEO_AUTH、EOS_AUTH 配置也只从对应 HRPM_* 环境变量读取。门户链接由 HRPM_PORTAL_ORIGIN 设置，未配置使用 example.invalid，避免开发环境误跳生产站点。

原人名及外部账号名统一替换为示例标识，保留现有匿名员工编号及别名关系；生产部署必须通过私有配置恢复合法业务身份映射，不可直接用脱敏开发副本覆盖生产配置。

历史提交曾含未脱敏凭据，清理当前文件不等于清除历史；必须另行限制访问、轮换凭据及清理历史。严禁上传真实业务数据、凭据、会话或映射表。
