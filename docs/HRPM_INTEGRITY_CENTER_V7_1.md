> 2026-12-03 精简调整：本页记载历史实现。独立管理页面已移除；只读接口和测试保留。当前范围以 [HRPM_LEAN_ROADMAP](HRPM_LEAN_ROADMAP.md) 为准，原页面验收取消。

# V7.1-D：数据异常管理中心

管理端正式与演示页面均新增「数据管理 → 数据异常」，默认按严重程度排序，显示全库发现项、严重异常、待核对事项，支持月份/级别/关键词筛选及分页（40条）。项目行号唯一时可打开该月项目或费用页；项目不唯一不直接打开错误项目；无项目记录时可按人员和日期定位，或查看当月项目。展示只读巡检结果，不增加写入、自动修复或忽略异常功能。普通未关联排期不视为必然错误。刷新手动触发。正式接口仅管理员，模拟端同样限制角色。旧模拟存储不会被自动重写，既有无关联费用仍显示待核对。

本阶段未修改计费公式、未部署、未触及生产数据。两份管理 HTML 内联脚本和演示 JS 语法检查通过。正式 Python、HTTP 及真实浏览器回归仍需执行，不能视为上线验收。异常等级是保守建议而非业务最终判定。

## 已执行的模拟接口验收

使用已提交的演示 JS、内存存储、URL 与 Web Locks 替身实际检查：分类计数一致、巡检不改变状态、员工访问被拒绝、未关联排期具有人员日期定位、孤儿费用识别、缺失关联识别，6 项通过。初始虚构样本共196个发现项：190条未关联项目排期、3条旧自动费用、3条旧锁定费用；不是生产数据。等价脚本 preview/test_integrity_center_v71.cjs 已保存。当前容器 git ls-remote 确认因 DNS 无法访问 GitHub，正式 Python/HTTP 回归待在可访问仓库的环境执行。

## 上线前验收命令

在仓库开发分支根目录执行：

```sh
node preview/test_demo_v7.cjs
node preview/test_project_identity_v71.cjs
node preview/test_transfer_v71.cjs
node preview/test_integrity_center_v71.cjs
cd source/hrpm/code
python3 -m py_compile server.py hrpm_task_confirmation.py hrpm_staff_view.py video_schedule_parser.py
python3 test_project_identity_v71.py
python3 test_schedule_integrity_v71.py
python3 test_transfer_audit_v71.py
python3 test_confirmation.py
python3 test_feedback.py
python3 test_staff_view.py
python3 test_hrpm_http.py
```

任何失败应先修复；生产数据仅允许先备份再只读巡检，禁止直接自动迁移或修复。完整浏览器验收还需核对导航、筛选分页、定位项目/成本、无权限与网络错误提示、移动端。
