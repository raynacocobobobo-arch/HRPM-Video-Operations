# HRPM V5.4 — 正式角色分流和公开字段投影

基准 b6a95ab。管理端与员工端从同一 /video-schedule 进入；后端根据统一登录 session 决定返回原管理 HTML 或新员工 HTML。员工 HTML 不含模拟数据，实时读取同一后端公开投影，默认打开任务工作台，保留项目总览、排期、表格、人员、日历、统计页面。原管理员写入权限不放宽；员工只可确认、反馈本人任务（原管理员处理异常权限不变）。client 或未关联的 viewer 禁止进入内部 HRPM；管理员正常访问。身份暂按登录名与排期/人员档案精确匹配，不猜测企业微信映射。无排期但在人员档案中的员工可以访问。其他业务平台不在本次修改范围。

员工 GET data 改用 hrpm_staff_view.project_staff_data：按项目、节点、子任务、人员排期和人员档案分别允许明确的公开字段，不透传未知对象、财务、内部备注、私人联系方式、他人反馈原文。仍保留工作内容等业务自由文本，不能保证人工录入的文字本身不含敏感内容，部署前审核数据。员工公开数据不做模糊项目名关联。正式员工工作台仍走本人任务 API。管理员保留原完整数据接口。

## 云端安装增量
- server.py 与 hrpm_task_confirmation.py、hrpm_staff_view.py 放在实际综合服务源码目录；不要直接覆盖现有完整服务，先在测试环境合并实际差异。
- video_schedule_dashboard.html（管理端）和 video_schedule_staff.html（新员工端）都须部署到实际 VIDEO_DIR，默认 ~/.hermes/crm/video-dept；未找到对应 HTML 返回 503，不回退到管理页。
- test_hrpm_http.py 已补新模块依赖、角色路由、财务隔离、client/未关联账号及禁止员工改金额等检查。先运行 python3 -m unittest -v test_staff_view，再运行前版测试和 test_hrpm_http.py。HTTP 脚本此轮未运行完整服务。
- 模块 4 组本地 unittest 实际通过，Git blob 与本地文件哈希一致；新员工 HTML 内联 JS 语法通过，检查无内嵌模拟数据。完整 HTTP、浏览器、真数据/账号及移动端回归仍待做。

## 剩余
正式八模块导航整合、员工日/周/月工时饱和度及图表明细、跨月稳定 ID、完整模拟后端、事件与 Agent 授权写入等按 V5.3 执行规范继续。旧演示入口和实际员工页不等同；本轮仅正式源码改动，不更新 Pages。不得部署生产或发送真实通知。
