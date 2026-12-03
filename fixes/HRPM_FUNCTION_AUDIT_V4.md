# HRPM 功能复核（V4）
基准：原始 ZIP cbd589d；开发基准 25f20b6。
原 server.py 具有 28 个 /api/video-schedule/* 路由，原 HTML 静态引用 24 个。未直接调用的四个路由：
- timeline-day-save：主项目普通文字节点单日保存；
- timeline-day-move：主项目整日移动；
- subtask-timeline-save：子任务普通文字节点单日保存；
- subtask-timeline-move：子任务整日移动。
已有 project-day-save、subtask-day-save（含关联员工编辑）和单节点拖动，保留。旧文字保存修为保留 staff/link_id 节点；整日移动校验同月日期和唯一匹配的员工排期，冲突拒绝。合成数据 HTTP 验证通过：文字保存保留关联、整日移动同步人员及自动成本、非法跨月和只读写入拒绝、子任务文字保存与移动；既有七组烟雾检查通过。
另发现 openProjectOverview、clearProjectPick 无直接调用；跨月详情 mp 作用域错误，待前端修正。原12页面均有业务意义，不能删除。动态 /api/ + key 调用采一、采四不可按静态字符串缺失判断未用；CRM、库存、项目中心、其他平台路由由各自模块负责。
视图规划：项目台账默认业务列，自选完整字段；项目节点独立入口；经营台账显示金额/成本/纪要；保留项目甘特、人员排期、每日排期、统计、结算及外部协作。生产共用 DATA.months[month].projects 和原 API，不复制数据表。当前提交仅完成后端恢复安全检查，前端另行提交。历史凭据仍需清理。
