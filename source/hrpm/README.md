# HRPM 源码（脱敏版）

生成时间：2026-12-03 13:56
代码总量：513 KB（不含任何数据）

## 这是什么

HRPM = 视频部人员项目一体化管理平台，跑在 8765 端口。
**注意：HRPM 不是独立项目**，后端代码混在一个大 `server.py` 里（该文件还包含工作台门户、婚礼CRM、石化/采一/采四任务平台、SSO 登录等模块）。

## 文件说明

| 文件 | 大小 | 说明 |
|---|---|---|
| `code/server.py` | 338 KB | **后端全部代码**（6500 行）。HRPM 相关路由和业务逻辑在里面，同时含其他模块 |
| `code/video_schedule_dashboard.html` | 164 KB | HRPM 前端单页（HTML+CSS+JS 全内联） |
| `code/video_schedule_parser.py` | 11 KB | 排期数据解析器 |
| `data_schema.md` | - | 数据结构字段说明（**无任何真实值**） |

## 脱敏说明

已做的事：
- **所有真实人名替换为「员工01」「员工02」…**，共 40 人，映射一致（同一人在所有文件里同一编号）
- 已确认代码里**没有硬编码的密码/密钥/token**（密码存在独立的 `identity.json`，不在源码中）
- 未包含任何数据文件（数据 5.1 GB 全在备份目录，一行代码都没进包）

保留未改：
- 服务器路径 `/home/ubuntu/...`（无敏感信息）
- 监听地址 `127.0.0.1` / `0.0.0.0`
- 中文字符串常量（业务词汇）

## HRPM 关键代码位置（server.py）

- `VIDEO_DIR` / `VIDEO_DATA_FILE` / `VIDEO_DASHBOARD_FILE` — 常量定义（文件开头）
- `_petro_write_hrpm` / `_petro_write_hrpm_post` / `_petro_write_hrpm_project` — 从任务平台写 HRPM
- `_petro_hrpm_name` — 项目名生成规则
- `_free_shooters_on` — 按 HRPM 排期算空闲摄影师
- `USERS` / `ADMIN_USERS` — 权限白名单（人名已脱敏）

## 架构

```
浏览器 (video_schedule_dashboard.html)
    ↓ fetch /api/video-schedule/*
server.py (http.server 单文件，8765 端口)
    ↓ 读写 JSON
video_schedule_data.json (1.8 MB，本项目/排期/人员)
```

无框架、无数据库，纯 Python 标准库 + 单页 HTML。
