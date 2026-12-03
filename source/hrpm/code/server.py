#!/usr/bin/env python3
"""CRM API Server v4.04 — HRPM 地点/任务栏去重（只写拍摄+地点，不再重复项目名）"""
import json, os, sys, csv, io
from datetime import datetime, date, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse, parse_qs, quote
import hashlib, secrets
import threading, tempfile
from functools import wraps
import expense_flow as ef
import hrpm_task_confirmation as hrpm_tasks
import hrpm_staff_view as hrpm_staff

CRM_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(CRM_DIR, "sales_funnel.json")
PROFILES_FILE = os.path.join(CRM_DIR, "client_profiles.json")
STAFF_FILE = os.path.join(CRM_DIR, "staff_list.json")
DASHBOARD_FILE = os.path.join(CRM_DIR, "dashboard_live.html")
VIDEO_DIR = os.path.expanduser("~/.hermes/crm/video-dept")
VIDEO_DATA_FILE = os.path.join(VIDEO_DIR, "video_schedule_data.json")
VIDEO_DASHBOARD_FILE = os.path.join(VIDEO_DIR, "video_schedule_dashboard.html")
VIDEO_STAFF_FILE = os.path.join(VIDEO_DIR, "video_schedule_staff.html")
VIDEO_UPLOAD_DIR = os.path.join(VIDEO_DIR, "uploads")
PUBLISH_DIR = os.path.expanduser("~/.hermes/crm/medical-publish")
PUBLISH_DATA_FILE = os.path.join(PUBLISH_DIR, "publish_tracker_data.json")  # legacy, kept for migration/backups
PUBLISH_DATA_FILES = {
    "renmin": os.path.join(PUBLISH_DIR, "hospital_publish_renmin.json"),
    "huabei": os.path.join(PUBLISH_DIR, "hospital_publish_huabei.json"),
}
PUBLISH_CONFIGS = {
    "renmin": {
        "project": "示例医院甲账号运营项目",
        "title": "示例医院甲6账号发布统计表",
        "accounts": ["示例医院甲官方蓝V", "示例账号01", "示例账号02", "示例账号03", "示例账号04", "示例账号05"],
    },
    "huabei": {
        "project": "示例医院乙账号运营项目",
        "title": "示例医院乙6账号发布统计表",
        "accounts": ["示例医院乙", "示例账号06", "示例账号07", "示例账号08", "示例账号09", "口腔医学中心"],
    },
}
PUBLISH_DASHBOARD_FILE = os.path.join(PUBLISH_DIR, "publish_tracker.html")
PROJECT_CENTER_FILE = os.path.expanduser("~/.hermes/crm/project-center/index.html")
PROJECT_CENTER_DATA_FILE = os.path.expanduser("~/.hermes/crm/project-center/data.json")
EXPENSE_FILE = os.path.expanduser("~/.hermes/crm/project-center/expenses.json")
COMMUNICATIONS_FILE = os.path.join(VIDEO_DIR, "communications.json")
VENUE_DIR = os.path.expanduser("~/.hermes/crm/venue")
VENUE_FILE = os.path.join(VENUE_DIR, "venue.html")
VENUE_DATA_FILE = os.path.join(VENUE_DIR, "venues.json")
VENUE_UPLOAD_DIR = os.path.join(VENUE_DIR, "files")
EXPENSE_TYPES = ["餐水费", "货拉拉", "打车", "加油", "充电", "采购", "设备租金", "车辆租赁", "高速费", "其他"]
PETRO_DIR = os.path.expanduser("~/.hermes/crm/petro")
PETRO_DATA_FILE = os.path.join(PETRO_DIR, "tasks.json")
PETRO_FILE = os.path.join(PETRO_DIR, "index.html")
PETRO_UPLOAD_DIR = os.path.join(PETRO_DIR, "uploads")
PETRO_STATUS = ["待接单", "已安排", "已完成", "已取消"]
PETRO_TASK_TYPES = ["纯拍摄", "纯后期", "拍摄+后期"]
PETRO_POST_TYPES = ["剪辑", "平面制作", "包装动画"]
PETRO_POST_ROLE = {"剪辑": "剪辑师", "平面制作": "平面设计师", "包装动画": "包装师"}
PETRO_POST_KIND = {"剪辑": "剪辑", "平面制作": "平面", "包装动画": "包装"}
PETRO_CATEGORIES = ["日常任务", "项目制作"]
PETRO_PROJECT_TYPES = ["企业宣传片", "产品宣传片", "纪录片/专题片", "活动/会议拍摄", "短视频/抖音", "微电影", "动画/MG动画", "AI视频制作", "舞台舞美搭建", "平面设计", "其他"]
PETRO_PROJECT_PURPOSES = ["官网展示", "社交媒体推广", "内部会议/总结", "招商/路演", "投标/申报", "展会播放", "门店/展厅播放", "员工培训", "其他"]
PETRO_PF = {"key": "petro", "label": "石化", "dir": PETRO_DIR, "data_file": PETRO_DATA_FILE,
            "index_file": PETRO_FILE, "upload_dir": PETRO_UPLOAD_DIR,
            "page": "/petro", "api": "/api/petro/", "hrpm_prefix": "石化", "hrpm_type": "石化"}

# ─── 采一 / 采四 任务发布平台（表单与 HRPM 同步逻辑完全复用石化平台，仅数据目录/登录人/项目名前缀不同）───
TASK_PLATFORM_USERS = ["员工12", "员工20", "员工37", "员工02"]

# ─── 婚礼拍摄手册 2.0 后台（V50）可编辑人员（与 identity.json 的 shotlist=admin 保持一致）───
SHOTLIST_ADMIN_USERS = ("员工34", "员工12", "员工06", "员工40", "员工10")
TASK_PLATFORMS = {}
for _pk, _plabel in (("cai1", "采一"), ("cai4", "采四")):
    _pdir = os.path.expanduser("~/.hermes/crm/" + _pk)
    TASK_PLATFORMS[_pk] = {
        "key": _pk, "label": _plabel, "dir": _pdir,
        "data_file": os.path.join(_pdir, "tasks.json"),
        "index_file": os.path.join(_pdir, "index.html"),
        "upload_dir": os.path.join(_pdir, "uploads"),
        "page": "/" + _pk, "api": "/api/" + _pk + "/",
        "hrpm_prefix": _plabel, "hrpm_type": _plabel,
    }


def _tp_of_path(path):
    """按 URL 判断属于哪个任务发布平台（/cai1、/api/cai1/*），非任务平台返回 None。"""
    for _p in TASK_PLATFORMS.values():
        if path == _p["page"] or path.startswith(_p["api"]):
            return _p
    return None


def _tp_load(pf):
    if not os.path.exists(pf["data_file"]):
        return {"version": "1.0", "seq": 1, "tasks": []}
    try:
        with open(pf["data_file"], "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        raise _VideoSyncConflict("任务数据读取失败，已禁止覆盖原文件") from exc


def _tp_save(pf, data):
    d = os.path.dirname(pf["data_file"])
    os.makedirs(d, exist_ok=True)
    if os.path.exists(pf["data_file"]):
        import shutil
        shutil.copy2(pf["data_file"], pf["data_file"] + ".bak")
    _write_json_atomic(pf["data_file"], data, indent=2)


def _tp_can_access(name):
    return name in TASK_PLATFORM_USERS


def _tp_body_fields(body):
    """把发布/编辑请求体归一成任务字段（与石化平台表单字段一致）。"""
    def _g(k):
        return str(body.get(k, "") or "").strip()
    def _bl(k):
        return [str(x).strip() for x in ((body.get("brief") or {}).get(k) or []) if str(x).strip()]
    def _bs(k):
        return str((body.get("brief") or {}).get(k) or "").strip()
    category = _g("category")
    if category not in PETRO_CATEGORIES:
        category = "日常任务"
    return {
        "category": category,
        "name": _g("name"), "task_type": _g("task_type"), "shoot_date": _g("shoot_date"),
        "photographer_count": _g("photographer_count"), "content": _g("content"),
        "post_types": [str(x).strip() for x in (body.get("post_types") or []) if str(x).strip()],
        "post_note": _g("post_note"), "deadline": _g("deadline"), "platform": _g("platform"),
        "arrival_time": _g("arrival_time"), "location": _g("location"),
        "contact_name": _g("contact_name"), "contact_phone": _g("contact_phone"),
        "shoot_days": _g("shoot_days"), "files": (body.get("files") or []),
        "_files_given": ("files" in body),
        "brief": {
            "project_types": _bl("project_types"), "purpose": _bl("purpose"),
            "duration": _bs("duration"), "aspect_ratio": _bs("aspect_ratio"),
            "resolution": _bs("resolution"), "delivery_format": _bs("delivery_format"),
            "narration": _bs("narration"), "voice_style": _bs("voice_style"),
            "language": _bs("language"), "music": _bs("music"),
            "need_shoot": _bs("need_shoot"), "materials": _bl("materials"),
            "script_status": _bs("script_status"), "budget": _bs("budget"),
        },
    }


def _tp_validate(f):
    """校验任务字段，返回错误信息（空串=通过）；必要时补全 task_type。"""
    if not f["name"]:
        return "请填写项目名称"
    if f["category"] == "项目制作":
        if not f["brief"]["project_types"]:
            return "请选择项目类型"
        if not f["brief"]["purpose"]:
            return "请选择预期用途"
        if not f["content"]:
            return "请填写大致内容/主题"
        if not f["deadline"]:
            return "请填写期望交片时间"
        return ""
    tt = f["task_type"]
    if tt not in PETRO_TASK_TYPES:
        tt = "纯拍摄" if f["shoot_date"] else "纯后期"
        f["task_type"] = tt
    if "拍摄" in tt and not f["shoot_date"]:
        return "选择了拍摄，请填写拍摄日期"
    if "后期" in tt:
        if not f["post_types"]:
            return "选择了后期，请勾选后期类型（剪辑/平面制作/包装动画）"
        if not f["deadline"]:
            return "选择了后期，请填写交片时间"
    return ""


def _tp_apply(task, f, pf, is_new=False):
    task["category"] = f["category"]
    task["name"] = _petro_task_name(f["name"], pf)
    if f["category"] == "项目制作":
        task["task_type"] = ""
        task["content"] = f["content"]
        task["deadline"] = f["deadline"]
        task["contact_name"] = f["contact_name"]
        task["contact_phone"] = f["contact_phone"]
        task["brief"] = f["brief"]
        task["platform"] = f["platform"]
    else:
        for k in ("task_type", "shoot_date", "photographer_count", "content", "post_types",
                  "post_note", "deadline", "platform", "arrival_time", "location",
                  "contact_name", "contact_phone", "shoot_days"):
            task[k] = f[k]
    if is_new or f.get("_files_given"):
        task["files"] = f["files"]
    return task


def _tp_write_hrpm(task, pf):
    """接单/同步写 HRPM：项目制作立项不排人；日常任务按拍摄/后期分别登记节点。"""
    if task.get("category", "日常任务") == "项目制作":
        return _petro_write_hrpm_project(task, pf)
    tt = task.get("task_type", "")
    if not tt:
        tt = "纯拍摄" if task.get("shoot_date") else "纯后期"
        task["task_type"] = tt
    written = []
    if "拍摄" in tt:
        written += _petro_write_hrpm(task, pf)
    if "后期" in tt:
        written += _petro_write_hrpm_post(task, pf)
    return written


def _load_petro():
    return _tp_load(PETRO_PF)


def _save_petro(data):
    _tp_save(PETRO_PF, data)


def _petro_available_staff(shoot_date):
    """返回 shoot_date 当天空闲的摄影师列表（基于 HRPM 排期），带别名归一。"""
    photographers = list(VIDEO_ROLE_ORDER.get("摄影师", []))
    if not os.path.exists(VIDEO_DATA_FILE) or not shoot_date:
        return photographers
    try:
        month = str(shoot_date)[:7]
        vdata = load_video_data_file()
        mdata = vdata.get("months", {}).get(month, {})
        busy = set()
        for s in mdata.get("staff", []):
            for a in s.get("assignments", []):
                if str(a.get("date", ""))[:10] == str(shoot_date)[:10]:
                    busy.add(s.get("name", ""))
        # 别名归一：员工13=员工16，员工48=员工11
        alias = {"员工13": "员工16", "员工48": "员工11"}
        busy_norm = {alias.get(n, n) for n in busy}
        free = [p for p in photographers if alias.get(p, p) not in busy_norm]
        return free
    except Exception:
        return photographers

def _petro_visible_tasks(data, info):
    """按角色过滤可见任务：client 只看自己发布的，其余看全部。"""
    tasks = data.get("tasks", [])
    role = (info or {}).get("role", "")
    name = (info or {}).get("name", "")
    if role == "client":
        tasks = [t for t in tasks if t.get("client") == name]
    return tasks


def _petro_task_name(raw, pf=None):
    """发布/编辑任务时统一给任务名加单位前缀（如「石化」「采一」，幂等，已带则不加）。"""
    p = pf or PETRO_PF
    pfx = p["hrpm_prefix"]
    name = str(raw or "").strip()
    if name and not name.startswith(pfx):
        name = pfx + name
    return name


def _petro_hrpm_name(task, pf=None):
    """生成 HRPM 项目名：<M.D><单位><任务名>。拍摄取 shoot_date，纯后期取 deadline，无日期只加单位前缀。"""
    p = pf or PETRO_PF
    pfx = p["hrpm_prefix"]
    name = str(task.get("name", "")).strip()
    if name.startswith(pfx):
        name = name[len(pfx):].strip()
    if task.get("category", "日常任务") == "项目制作":
        return pfx + name
    tt = task.get("task_type", "")
    if not tt:
        tt = "纯拍摄" if task.get("shoot_date") else "纯后期"
    src = task.get("shoot_date", "") if "拍摄" in tt else task.get("deadline", "")
    d = _petro_norm_date(src)
    md = ""
    if d:
        parts = d.split("-")
        if len(parts) == 3:
            md = "%d.%d" % (int(parts[1]), int(parts[2]))
    return (md + pfx if md else pfx) + name


def _petro_write_hrpm(task, pf=None):
    """接单登记：创建/复用 HRPM 项目（名字带 M.D 单位前缀），记录拍摄节点，不排人。返回写入明细。"""
    p = pf or PETRO_PF
    shoot_date = str(task.get("shoot_date", "")).strip()
    if not shoot_date or not os.path.exists(VIDEO_DATA_FILE):
        return []
    month = shoot_date[:7]
    vdata = load_video_data_file()
    _ensure_video_defaults(vdata)
    mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
    proj_name = _petro_hrpm_name(task, p)
    location = str(task.get("location", "")).strip()
    # 地点/任务栏只写「拍摄」(+地点)：项目名已在甘特图行首，content 不再重复拼接（2026-12-01 用户定）
    node_content = "拍摄" + ("（" + location + "）" if location else "")
    projects = mdata.setdefault("projects", [])
    proj = next((x for x in projects if (x.get("name") or "").strip() == proj_name), None)
    if not proj:
        next_row = max([int(x.get("row", 0) or 0) for x in projects] + [7]) + 1
        proj = {"row": next_row, "name": proj_name, "project_no": "", "type": p["hrpm_type"], "owner": "",
                "stage": "已排期", "priority": "普通", "timeline": [],
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        projects.append(proj)
    proj.setdefault("timeline", []).append({"date": shoot_date, "content": node_content})
    if shoot_date not in mdata.setdefault("dates", []):
        mdata["dates"].append(shoot_date)
        mdata["dates"] = sorted(mdata["dates"])
    save_video_data_file(vdata)
    return [{"name": proj_name, "date": shoot_date, "month": month, "kind": "拍摄", "content": node_content}]


def _petro_norm_date(s):
    """把常见日期写法归一到 YYYY-MM-DD（2026-10-30 / 10月30日 / 10.30），失败返回空串。"""
    import re as _re
    s = str(s or "").strip()
    if not s:
        return ""
    m = _re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _re.search(r"(\d{1,2})月(\d{1,2})", s)
    if m:
        return "%04d-%02d-%02d" % (date.today().year, int(m.group(1)), int(m.group(2)))
    m = _re.search(r"^(\d{1,2})[./](\d{1,2})$", s)
    if m:
        return "%04d-%02d-%02d" % (date.today().year, int(m.group(1)), int(m.group(2)))
    return ""


def _petro_post_staff(task):
    """返回任务后期类型对应的可选后期人员池：[{name, kind, type}]，按后期类型过滤、按姓名去重。"""
    post_types = [str(p).strip() for p in (task.get("post_types") or []) if str(p).strip()]
    if not post_types:
        post_types = list(PETRO_POST_TYPES)
    pool, seen = [], set()
    for pt in post_types:
        role = PETRO_POST_ROLE.get(pt)
        kind = PETRO_POST_KIND.get(pt)
        if not role or not kind:
            continue
        for nm in VIDEO_ROLE_ORDER.get(role, []):
            if nm in seen:
                continue
            seen.add(nm)
            pool.append({"name": nm, "kind": kind, "type": pt})
    return pool


def _petro_decorate(task):
    """给待接单任务补任务类型 + 拍摄空闲摄影师 + 后期人员池，供接单界面渲染。"""
    if task.get("category", "日常任务") == "项目制作":
        task["available"] = []
        task["post_staff"] = []
        return task
    tt = task.get("task_type", "")
    if not tt:
        tt = "纯拍摄" if task.get("shoot_date") else "纯后期"
        task["task_type"] = tt
    task["available"] = _petro_available_staff(task.get("shoot_date", "")) if "拍摄" in tt else []
    task["post_staff"] = _petro_post_staff(task) if "后期" in tt else []
    return task


def _petro_write_hrpm_post(task, pf=None):
    """接单登记后期：在 HRPM 项目加交片节点，不排人。日期取 deadline 归一、无则拍摄日期、再无则跳过。"""
    p = pf or PETRO_PF
    if not os.path.exists(VIDEO_DATA_FILE):
        return []
    d = _petro_norm_date(task.get("deadline", "")) or _petro_norm_date(task.get("shoot_date", ""))
    if not d:
        return []
    month = d[:7]
    vdata = load_video_data_file()
    _ensure_video_defaults(vdata)
    mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
    proj_name = _petro_hrpm_name(task, p)
    content = "后期"
    projects = mdata.setdefault("projects", [])
    proj = next((x for x in projects if (x.get("name") or "").strip() == proj_name), None)
    if not proj:
        next_row = max([int(x.get("row", 0) or 0) for x in projects] + [7]) + 1
        proj = {"row": next_row, "name": proj_name, "project_no": "", "type": p["hrpm_type"], "owner": "",
                "stage": "已排期", "priority": "普通", "timeline": [],
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        projects.append(proj)
    proj.setdefault("timeline", []).append({"date": d, "content": content})
    if d not in mdata.setdefault("dates", []):
        mdata["dates"].append(d)
        mdata["dates"] = sorted(mdata["dates"])
    save_video_data_file(vdata)
    return [{"name": proj_name, "date": d, "month": month, "kind": "后期", "content": content}]


def _petro_write_hrpm_project(task, pf=None):
    """项目制作接单：在 HRPM 立项——创建项目（stage=筹备中），不排人，仅记一条「立项」节点（date=期望交片）。"""
    p = pf or PETRO_PF
    if not os.path.exists(VIDEO_DATA_FILE):
        return []
    d = _petro_norm_date(task.get("deadline", ""))
    if not d:
        return []
    month = d[:7]
    vdata = load_video_data_file()
    _ensure_video_defaults(vdata)
    mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
    proj_name = _petro_hrpm_name(task, p)
    projects = mdata.setdefault("projects", [])
    proj = next((x for x in projects if (x.get("name") or "").strip() == proj_name), None)
    if not proj:
        next_row = max([int(x.get("row", 0) or 0) for x in projects] + [7]) + 1
        proj = {"row": next_row, "name": proj_name, "project_no": "", "type": p["hrpm_type"], "owner": "",
                "stage": "筹备中", "priority": "普通", "timeline": [],
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        projects.append(proj)
    content = "立项"
    proj.setdefault("timeline", []).append({"date": d, "content": content})
    if d not in mdata.setdefault("dates", []):
        mdata["dates"].append(d)
        mdata["dates"] = sorted(mdata["dates"])
    save_video_data_file(vdata)
    return [{"name": proj_name, "date": d, "month": month, "kind": "项目", "content": content}]


def _petro_clear_hrpm_refs(refs, pf=None):
    """Remove only uniquely identifiable legacy nodes. Preserve all projects."""
    if not refs or not os.path.exists(VIDEO_DATA_FILE):
        return
    with _VIDEO_WRITE_LOCK:
        vdata = load_video_data_file()
        changed = False
        for ref in refs:
            month = str(ref.get("month") or "").strip()
            name = str(ref.get("name") or "").strip()
            day = str(ref.get("date") or "").strip()
            content = str(ref.get("content") or "")
            if not (month and name and day and content):
                raise _VideoSyncConflict("同步引用不完整，请人工核对排期后重试")
            mdata = (vdata.get("months") or {}).get(month) or {}
            candidates = []
            for proj in mdata.get("projects") or []:
                if (proj.get("name") or "").strip() != name:
                    continue
                for node in proj.get("timeline") or []:
                    if node.get("date") == day and node.get("content") == content:
                        candidates.append((proj, node))
            if len(candidates) > 1:
                raise _VideoSyncConflict("存在多条相同排期，无法安全同步，请人工核对")
            if candidates:
                proj, node = candidates[0]
                if set(node) - {"date", "content"}:
                    raise _VideoSyncConflict("关联排期已人工编辑，请人工核对后同步")
                proj["timeline"] = [n for n in proj["timeline"] if n is not node]
                changed = True
        if changed:
            save_video_data_file(vdata)


def _load_project_center():
    if not os.path.exists(PROJECT_CENTER_DATA_FILE):
        return {"projects": [], "seq": 512, "notices": []}
    with open(PROJECT_CENTER_DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def _save_project_center(data):
    d = os.path.dirname(PROJECT_CENTER_DATA_FILE)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(PROJECT_CENTER_DATA_FILE):
        import shutil
        shutil.copy2(PROJECT_CENTER_DATA_FILE, os.path.join(d, "data.json.bak." + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
    _write_json_atomic(PROJECT_CENTER_DATA_FILE, data)

def _load_venues():
    if not os.path.exists(VENUE_DATA_FILE):
        return {"version": 1, "venues": []}
    try:
        with open(VENUE_DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"version": 1, "venues": []}

def _save_venues(data):
    d = os.path.dirname(VENUE_DATA_FILE)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(VENUE_DATA_FILE):
        import shutil
        shutil.copy2(VENUE_DATA_FILE, os.path.join(d, "venues.json.bak." + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
    tmp = VENUE_DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, VENUE_DATA_FILE)

def _venue_unlink(disk_name):
    if not disk_name:
        return
    if ".." in disk_name or "/" in disk_name or "\\" in disk_name:
        return
    try:
        fp = os.path.join(VENUE_UPLOAD_DIR, disk_name)
        if os.path.exists(fp):
            os.remove(fp)
    except Exception:
        pass

def _pc_num(v):
    if v is None: return 0
    if isinstance(v, (int, float)): return v
    s = str(v).strip().replace(",", "").replace("，", "")
    if not s: return 0
    try: return float(s)
    except Exception: return 0

def _load_expenses():
    if not os.path.exists(EXPENSE_FILE):
        return {"version": 1, "seq": 1, "expenses": []}
    with open(EXPENSE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def _save_expenses(data):
    d = os.path.dirname(EXPENSE_FILE)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(EXPENSE_FILE):
        import shutil
        shutil.copy2(EXPENSE_FILE, os.path.join(d, "expenses.json.bak." + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
    with open(EXPENSE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

def _load_communications():
    if not os.path.exists(COMMUNICATIONS_FILE):
        return {"version": 1, "seq": 1, "communications": []}
    with open(COMMUNICATIONS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def _write_json_atomic(path, data, indent=1):
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".hrpm_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _save_communications(data):
    d = os.path.dirname(COMMUNICATIONS_FILE)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(COMMUNICATIONS_FILE):
        import shutil
        shutil.copy2(COMMUNICATIONS_FILE, os.path.join(d, "communications.json.bak." + datetime.now().strftime("%Y%m%d_%H%M%S_%f")))
    _write_json_atomic(COMMUNICATIONS_FILE, data)

def _load_ai_config():
    """运行时从 Hermes config.yaml 读 DeepSeek 接口配置（key 不落代码、不外泄）。"""
    cfg_path = os.path.expanduser("~/.hermes/config.yaml")
    try:
        import yaml
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        prov = (cfg.get("providers") or {}).get("deepseek") or {}
        key = str(prov.get("api_key") or "").strip()
        base = str(prov.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
        if not key or key.startswith("\u00ab") or "redacted" in key.lower():
            return "", base
        return key, base
    except Exception:
        return "", "https://api.deepseek.com/v1"

def _ai_summarize_communication(text):
    """调用 DeepSeek 生成通话纪要。返回 (summary, error)；失败时 summary 为 None。"""
    key, base = _load_ai_config()
    if not key:
        return None, "AI 接口未配置"
    import requests
    try:
        r = requests.post(
            base + "/chat/completions",
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "你是恩万传媒的项目助理。把下面的通话/沟通记录整理成一份简洁的会议纪要，分三块：①共识结论 ②待办事项 ③关注点，每条一句话，口语化直接，不写空话套话；信息不足就如实说明。"},
                    {"role": "user", "content": text[:8000]},
                ],
                "temperature": 0.3,
                "max_tokens": 900,
            },
            timeout=60,
        )
        data = r.json()
        try:
            content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        except Exception:
            content = ""
        if not content:
            return None, "AI 返回为空"
        return content, None
    except Exception as e:
        return None, str(e)

# Legacy auth settings; no credential defaults.
AUTH_USER = os.environ.get("HRPM_AUTH_USER", "")
AUTH_PASS = os.environ.get("HRPM_AUTH_PASS", "")
VIDEO_AUTH_USER = os.environ.get("HRPM_VIDEO_AUTH_USER", "")
VIDEO_AUTH_PASS = os.environ.get("HRPM_VIDEO_AUTH_PASS", "")
HOSPITAL_AUTH_USER = os.environ.get("HRPM_HOSPITAL_AUTH_USER", "")
HOSPITAL_AUTH_PASS = os.environ.get("HRPM_HOSPITAL_AUTH_PASS", "")
EOS_AUTH_USER = os.environ.get("HRPM_EOS_AUTH_USER", "")
EOS_AUTH_PASS = os.environ.get("HRPM_EOS_AUTH_PASS", "")
TOKEN_SECRET = hashlib.sha256(secrets.token_hex(32).encode()).hexdigest()
hospital_active_tokens = set()

# ─── 统一多用户账号体系（CRM / HRPM / EOS 三系统共用）───
USERS_FILE = os.path.join(CRM_DIR, "users.json")
# 统一 session：token -> {"name": 姓名, "role": "admin"/"viewer"}
sessions = {}
SESSIONS_FILE = os.path.join(CRM_DIR, "sessions.json")

def _load_sessions():
    global sessions
    try:
        with open(SESSIONS_FILE, encoding="utf-8") as f:
            sessions = json.load(f).get("sessions", {})
    except Exception:
        sessions = {}

def _save_sessions():
    try:
        tmp = SESSIONS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"sessions": sessions}, f, ensure_ascii=False)
        os.replace(tmp, SESSIONS_FILE)
    except Exception:
        pass

_load_sessions()  # 启动时加载已登录的 session（重启不丢）

def _cheka_list():
    d = os.path.expanduser("~/.hermes/cheka/archive")
    if not os.path.isdir(d):
        return []
    return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".enc"))

def _cheka_decrypt(date):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = open(os.path.expanduser("~/.hermes/cheka/key"), "rb").read()
    f = os.path.expanduser("~/.hermes/cheka/archive/{}.enc".format(date))
    data = open(f, "rb").read()
    nonce, ct = data[:12], data[12:]
    pt = AESGCM(key).decrypt(nonce, ct, None)
    return json.loads(pt.decode("utf-8"))

# 登录失败锁定：防暴力破解（按姓名锁定，连续失败 N 次锁 15 分钟）
login_fails = {}  # name -> {"count": int, "locked_until": float}
MAX_LOGIN_FAILS = 5
LOGIN_LOCK_SECONDS = 15 * 60

def _load_users():
    try:
        with open(USERS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"salt": secrets.token_hex(16), "users": {}}

def _save_users(u):
    import shutil as _sh
    if os.path.exists(USERS_FILE):
        _sh.copy2(USERS_FILE, USERS_FILE + ".bak")
    with open(USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(u, f, ensure_ascii=False, indent=2)

def _hash_pw(salt, pw):
    return hashlib.sha256((salt + pw).encode("utf-8")).hexdigest()

def _is_strong_pw(pw):
    if not pw or len(pw) < 8:
        return False
    return (any(c.islower() for c in pw) and any(c.isupper() for c in pw)
            and any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw))

def _gen_temp_pw():
    import string as _s, random as _r
    chars = (_r.sample(_s.ascii_lowercase, 2) + _r.sample(_s.ascii_uppercase, 2)
             + _r.sample(_s.digits, 2) + _r.sample("!@#$%^&*", 2))
    _r.shuffle(chars)
    return "".join(chars)

class ThreadingServer(ThreadingMixIn, HTTPServer):
    """多线程 HTTP 服务器"""
    daemon_threads = True
    allow_reuse_address = True

def _sync_video_project_dates(proj):
    """Recompute video project derived fields after manual edits."""
    timeline = proj.get("timeline") or []
    clean = []
    for item in timeline:
        d = str(item.get("date", "")).strip()
        c = str(item.get("content", "")).strip()
        if d or c:
            node = {"date": d, "content": c}
            for _k in ("staff", "start", "end", "kind", "link_id"):
                _v = item.get(_k)
                if _v not in (None, ""):
                    node[_k] = _v
            clean.append(node)
    clean.sort(key=lambda x: x.get("date") or "9999-99-99")
    proj["timeline"] = clean
    today = date.today().isoformat()
    if clean:
        dates = [x["date"] for x in clean if x.get("date")]
        proj["task_count"] = len(clean)
        proj["first_date"] = dates[0] if dates else proj.get("first_date", "")
        proj["last_date"] = dates[-1] if dates else proj.get("last_date", "")
        dated = [x for x in clean if x.get("date")]
        current = ""
        next_task = ""
        past = [x for x in dated if x.get("date", "") <= today]
        future = [x for x in dated if x.get("date", "") > today]
        if past:
            cur = past[-1]
            current = (cur.get("date", "") + " " + cur.get("content", "")).strip()
        elif dated:
            cur = dated[0]
            current = (cur.get("date", "") + " " + cur.get("content", "")).strip()
        if future:
            nxt = future[0]
            next_task = (nxt.get("date", "") + " " + nxt.get("content", "")).strip()
        proj["current_task"] = current
        proj["next_task"] = next_task
        proj["current_next"] = ("当前：" + current + ("\n下一步：" + next_task if next_task else "")) if current else ("下一步：" + next_task if next_task else "")
    else:
        fd = proj.get("first_date", "")
        ld = proj.get("last_date", "")
        proj["task_count"] = 0
        proj["current_task"] = ""
        proj["next_task"] = ""
        proj["current_next"] = ""
        if fd and ld and fd > ld:
            proj["first_date"], proj["last_date"] = ld, fd
    try:
        if proj.get("first_date") and proj.get("last_date"):
            d1 = date.fromisoformat(proj["first_date"])
            d2 = date.fromisoformat(proj["last_date"])
            proj["progress"] = max(1, (d2 - d1).days + 1)
        else:
            proj["progress"] = len(clean)
    except Exception:
        proj["progress"] = len(clean)
    return proj

def _parse_rate(rate_str, equipment=False):
    """从费率字符串中提取数字。支持 '700/800' 双费率格式。
    equipment=False → 取第一个数字（公司出设备）
    equipment=True  → 取第二个数字（自带设备），没有第二个取第一个
    例: '350/400', equipment=True → 400; '700', equipment=True → 700"""
    import re
    s = str(rate_str or '').strip()
    if not s: return 0
    parts = re.findall(r'\d+', s)
    if not parts: return 0
    if equipment and len(parts) >= 2:
        return int(parts[1])
    return int(parts[0])

def _video_locked_cost_links(project, day, name, blocks):
    """Locked auto costs belong to one exact task; never infer legacy allocation."""
    from collections import Counter
    links = Counter(str(b.get("link_id") or "") for b in blocks)
    locked = set()
    for c in project.get("costs", []):
        if not (c.get("locked") and c.get("source") == "排期自动"
                and c.get("staff_name") == name and c.get("date") == day):
            continue
        lid = str(c.get("link_id") or "")
        if not lid or links[lid] != 1 or lid in locked:
            raise _VideoSyncConflict("存在锁定的排期成本，无法唯一关联当前任务；请先核对成本")
        locked.add(lid)
    return locked


def _video_validate_link_input(data, month, day, blocks, row=None, subtask_id=None, employee=None):
    """Only reuse an existing link in its original editable scope; reject duplicates."""
    seen = set()
    for b in blocks:
        lid = str(b.get("link_id") or "").strip()
        if not lid:
            continue
        if lid in seen:
            raise _VideoSyncConflict("重复的排期关联 ID，请刷新后重试")
        seen.add(lid)
        assignments, nodes = [], []
        for m, md in data.get("months", {}).items():
            for person in md.get("staff", []):
                for a in person.get("assignments", []):
                    if str(a.get("link_id") or "") == lid:
                        assignments.append((m, person.get("name"), a))
            for p in md.get("projects", []):
                containers = [(None, p)] + [(st.get("id"), st) for st in p.get("subtasks", [])]
                for sid, container in containers:
                    for t in container.get("timeline", []):
                        if str(t.get("link_id") or "") == lid:
                            nodes.append((m, str(p.get("row")), sid, t))
        if len(assignments) != 1 or len(nodes) != 1:
            raise _VideoSyncConflict("排期关联不存在或重复，请先核对")
        am, who, a = assignments[0]
        nm, nr, ns, t = nodes[0]
        if (am != month or nm != month or a.get("date") != day or t.get("date") != day
                or str(a.get("project_row")) != nr or a.get("subtask_id") != ns or t.get("staff") != who):
            raise _VideoSyncConflict("排期关联不一致，请先核对")
        if employee is not None:
            if who != employee or ns is not None:
                raise _VideoSyncConflict("不可编辑其他人员或子任务的关联")
        elif nr != str(row) or ns != subtask_id:
            raise _VideoSyncConflict("不可复用其他项目或子任务的关联")


def _video_integrity_audit(data):
    """Read-only inventory; legacy records are reported, never guessed or repaired."""
    from collections import defaultdict, Counter
    assignments, nodes, costs = defaultdict(list), defaultdict(list), defaultdict(list)
    issues = []
    def issue(code, month, row="", link_id="", employee="", day="", cost_id=""):
        issues.append({"code": code, "month": month, "row": row, "link_id": link_id,
                       "employee": employee or "", "date": day or "", "cost_id": cost_id or ""})
    for month, m in data.get("months", {}).items():
        projects = m.get("projects", [])
        rows = Counter(str(p.get("row")) for p in projects)
        uids = Counter(p.get("project_uid") or p.get("demo_project_id") for p in projects)
        numbers = Counter(str(p.get("project_no") or "").strip() for p in projects)
        for p in projects:
            row = str(p.get("row"))
            if rows[row] > 1: issue("duplicate_project_row", month, row)
            uid = p.get("project_uid") or p.get("demo_project_id")
            if uid and uids[uid] > 1: issue("duplicate_project_uid", month, row)
            no = str(p.get("project_no") or "").strip()
            if no and numbers[no] > 1: issue("duplicate_project_number", month, row)
            for sid, container in [(None, p)] + [(st.get("id"), st) for st in p.get("subtasks", [])]:
                for t in container.get("timeline", []):
                    lid = t.get("link_id")
                    if lid:
                        nodes[str(lid)].append((month, row, sid, t.get("date"), t.get("staff")))
                    elif t.get("staff"):
                        issue("node_without_link", month, row, employee=t.get("staff"), day=t.get("date"))
            for c in p.get("costs", []):
                if c.get("source") != "排期自动": continue
                lid = c.get("link_id")
                if lid:
                    costs[str(lid)].append((month, row, c.get("date"), c.get("staff_name"), c.get("subtask_id")))
                else:
                    issue("legacy_locked_cost" if c.get("locked") else "legacy_auto_cost", month, row, employee=c.get("staff_name"), day=c.get("date"), cost_id=c.get("id"))
        for person in m.get("staff", []):
            for a in person.get("assignments", []):
                if a.get("kind") == "休假": continue
                row = str(a.get("project_row") or "")
                lid = a.get("link_id")
                if row and rows[row] != 1: issue("unknown_or_ambiguous_project", month, row, lid or "", person.get("name"), a.get("date"))
                if lid:
                    assignments[str(lid)].append((month, row, a.get("subtask_id"), a.get("date"), person.get("name")))
                elif row:
                    issue("assignment_without_link", month, row, employee=person.get("name"), day=a.get("date"))
                else:
                    issue("unassigned_project", month, employee=person.get("name"), day=a.get("date"))
    for lid in sorted(set(assignments) | set(nodes) | set(costs)):
        aa, nn, cc = assignments[lid], nodes[lid], costs[lid]
        ref = (aa or nn or cc)[0]
        if len(aa) != 1 or len(nn) != 1:
            issue("missing_or_duplicate_link", ref[0], ref[1], lid)
        elif aa[0] != nn[0]:
            issue("link_mismatch", ref[0], ref[1], lid)
        if len(cc) > 1:
            issue("duplicate_auto_cost", ref[0], ref[1], lid)
        for m, row, day, who, sid in cc:
            if len(aa) != 1 or aa[0] != (m, row, sid, day, who):
                issue("orphan_or_mismatched_cost", m, row, lid, who, day)
    return {"read_only": True, "counts": dict(Counter(i["code"] for i in issues)),
            "total": len(issues), "issues": issues}


def _video_transfer_assignment(data, month, source, target, old_day, new_day, link_id, expected):
    """Perform one exact transfer inside the request's existing write lock."""
    from copy import deepcopy
    if source == target or not all(_valid_video_month_day(month, day) for day in (old_day, new_day)):
        raise _VideoSyncConflict("请选择不同人员及同月有效日期")
    m = data.get("months", {}).get(month, {})
    people = m.get("staff", [])
    src = [p for p in people if p.get("name") == source]
    dst = [p for p in people if p.get("name") == target]
    if len(src) != 1 or len(dst) != 1 or dst[0].get("suspended") or data.get("staff_profiles", {}).get(target, {}).get("suspended"):
        raise _VideoSyncConflict("人员不存在、重复或已暂停")
    src, dst = src[0], dst[0]
    if not link_id or not isinstance(expected, dict):
        raise _VideoSyncConflict("旧排期缺少明确关联，请先核对")
    hits = [a for a in src.get("assignments", []) if a.get("link_id") == link_id and a.get("date") == old_day]
    if len(hits) != 1:
        raise _VideoSyncConflict("原排期不存在或已变更，请刷新")
    a = hits[0]
    keys = ("date", "start", "end", "time", "kind", "content", "project_row", "subtask_id", "task_id", "task_revision", "billing", "custom_amount", "equipment", "break_type", "break_custom", "time_slot")
    if any(a.get(k) != expected.get(k) for k in keys):
        raise _VideoSyncConflict("原排期已变更，请刷新")
    if a.get("subtask_id") is not None or a.get("kind") == "休假":
        raise _VideoSyncConflict("子任务请在项目排期调整，休假不可转派")
    _video_validate_link_input(data, month, old_day, [a], employee=source)
    projects = [p for p in m.get("projects", []) if str(p.get("row")) == str(a.get("project_row"))]
    if len(projects) != 1:
        raise _VideoSyncConflict("关联项目不唯一")
    p = projects[0]
    # Work on the request-local snapshot; save exactly once after both cost rebuilds succeed.
    new = deepcopy(a)
    new["date"] = new_day
    new["billing"] = "自动"
    new["custom_amount"] = ""
    new["equipment"] = "公司提供"
    src["assignments"].remove(a)
    dst.setdefault("assignments", []).append(new)
    _upsert_project_timeline_node(p, new_day, link_id, target, new.get("start", ""),
                                  new.get("end", ""), new.get("kind", ""), new.get("content", ""))
    for who, day, person in ((source, old_day, src), (target, new_day, dst)):
        _auto_sync_staff_costs(data, month, day, who, [x for x in person["assignments"] if x.get("date") == day])
        _recompute_video_staff_member(person)
    _sync_video_project_dates(p)
    if new_day not in m.setdefault("dates", []):
        m["dates"].append(new_day)
        m["dates"].sort()
    return new


def _auto_sync_staff_costs(vdata, month, day, name, blocks):
    """保存排期后自动同步到关联项目的成本统计"""
    import random
    profiles = vdata.get("staff_profiles", {})
    profile = profiles.get(name, {})
    day_rate_raw = str(profile.get("day_rate", "")).strip()
    half_rate_raw = str(profile.get("half_day_rate", "")).strip()
    
    projects = vdata.get("months", {}).get(month, {}).get("projects", [])
    # 收集当前保存的排期中关联了哪些项目
    synced = {}  # project_row → blocks
    for b in (blocks or []):
        prow = str(b.get("project_row", "") or "").strip()
        if not prow: continue
        synced.setdefault(prow, []).append(b)
    locked_by_row = {str(p.get("row")): _video_locked_cost_links(
        p, day, name, synced.get(str(p.get("row")), [])) for p in projects}
    # ① 全局清理：删除该员工此日期所有项目的旧自动条目（锁定条目不删）。
    #    这样员工从某项目/子任务被移除后，孤儿成本也能一并清掉，不再残留。
    for proj in projects:
        costs = proj.setdefault("costs", [])
        costs[:] = [c for c in costs if not (
            c.get("source") == "排期自动" and c.get("staff_name") == name
            and c.get("date") == day and not c.get("locked")
        )]
    # ② 无费率则不重新生成（但上面已完成清理）
    if not day_rate_raw and not half_rate_raw:
        return
    
    # ③ 按当前排期关联的项目重新生成
    for prow, pblocks in synced.items():
        proj = next((p for p in projects if str(p.get("row", "")) == prow), None)
        if not proj: continue
        costs = proj.setdefault("costs", [])
        for b in pblocks:
            if str(b.get("link_id") or "") in locked_by_row[prow]:
                continue
            start = str(b.get("start", "")).strip()
            end = str(b.get("end", "")).strip()
            break_type = str(b.get("break_type", "")).strip()
            break_custom = str(b.get("break_custom", "")).strip()
            # 根据设备字段选择费率（公司提供/自带设备）
            eq = str(b.get("equipment", "")).strip() == "自带设备"
            day_rate = _parse_rate(day_rate_raw, eq)
            half_rate = _parse_rate(half_rate_raw, eq)
            
            # 计算工作时长(小时)
            work_hours = 0
            if start and end:
                try:
                    sh, sm = map(int, start.split(":"))
                    eh, em = map(int, end.split(":"))
                    work_hours = (eh * 60 + em - sh * 60 - sm) / 60.0
                    if work_hours < 0: work_hours += 24
                except: pass
                # 扣除午休
                if break_type == "夏12-14:30":
                    work_hours = max(0, work_hours - 2.5)
                elif break_type == "冬12-14":
                    work_hours = max(0, work_hours - 2.0)
                elif break_type == "自定义":
                    try:
                        work_hours = max(0, work_hours - float(break_custom or 0))
                    except: pass
            
            # 判断计费: ≤4h → 半天, >4h → 全天
            if work_hours <= 4:
                amount = half_rate if half_rate else (day_rate / 2)
                billing = "半天"
            else:
                amount = day_rate
                billing = "全天"
            # 手动计费覆盖
            manual_billing = str(b.get("billing", "") or "").strip()
            if manual_billing == "半天":
                billing = "半天"
                amount = half_rate if half_rate else (day_rate / 2)
            elif manual_billing == "全天":
                billing = "全天"
                amount = day_rate
            elif manual_billing == "自定义":
                billing = "自定义"
                try:
                    amount = float(str(b.get("custom_amount", "") or "").strip())
                except:
                    pass
            
            content = str(b.get("content", "")).strip()
            sub_name = str(b.get("subtask_name", "") or "").strip()
            note = f"{name} {billing} {start}-{end}" + (f" {content}" if content else "")
            if sub_name:
                note = f"[子任务·{sub_name}] {note}"
            
            cost_id = "auto_" + secrets.token_hex(16)
            entry = {
                "id": cost_id,
                "date": day,
                "category": "人力成本",
                "subcategory": "兼职" if profile.get("employment") == "兼职" or "兼职" in name else "自有",
                "amount": round(amount, 2),
                "note": note,
                "source": "排期自动",
                "staff_name": name,
                "locked": False
            }
            if sub_name:
                entry["subtask_name"] = sub_name
            if b.get("link_id"):
                entry["link_id"] = b["link_id"]
            if b.get("subtask_id") is not None:
                entry["subtask_id"] = b["subtask_id"]
            costs.append(entry)
        
        proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

_VIDEO_WRITE_LOCK = threading.RLock()


class _VideoSyncConflict(Exception):
    pass


def _video_locked(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        with _VIDEO_WRITE_LOCK:
            return fn(*args, **kwargs)
    return run


def _ensure_video_project_uids(data):
    """Conservative legacy identity initialization. No project-name matching."""
    import uuid
    from collections import Counter, defaultdict
    entries = [(month, p) for month, m in sorted(data.get("months", {}).items())
               for p in m.get("projects", [])]
    number = lambda p: str(p.get("project_no") or "").strip()
    counts = Counter((m, number(p)) for m, p in entries if number(p))
    blocked = {n for (m, n), count in counts.items() if count > 1}
    existing = defaultdict(set)
    for m, p in entries:
        if p.get("project_uid") and number(p):
            existing[number(p)].add(p["project_uid"])
    for index, (m, p) in enumerate(entries):
        if p.get("project_uid"):
            continue
        n = number(p)
        if n and n not in blocked and not existing[n]:
            key = ["legacy-number", n]
        else:
            # Do not guess that an unlinked record belongs to an existing UID.
            key = ["legacy-record", m, str(p.get("row")), n]
            if sum(1 for mm, pp in entries if mm == m and str(pp.get("row")) == str(p.get("row"))) > 1:
                key.append(index)
        p["project_uid"] = "project_" + uuid.uuid5(uuid.NAMESPACE_URL, "hrpm:" + json.dumps(key, ensure_ascii=False)).hex
    return data


def _video_copy_target(project, projects):
    """Return existing continuation or reject conflicting identities/numbers."""
    uid = project["project_uid"]
    hits = [p for p in projects if p.get("project_uid") == uid]
    if len(hits) > 1:
        raise _VideoSyncConflict("目标月份存在重复项目身份，请先核对")
    number = str(project.get("project_no") or "").strip()
    if number and any(str(p.get("project_no") or "").strip() == number
                      and p.get("project_uid") != uid for p in projects):
        raise _VideoSyncConflict("目标月份已有相同编号但身份不同的项目，请先核对")
    return hits[0] if hits else None


def _preserve_video_billing(rec, previous):
    """Keep billing inputs only on the exact existing employee/link/scope."""
    if previous is not None:
        for k in ("time_slot", "break_type", "break_custom", "billing", "custom_amount", "equipment"):
            if k in previous:
                rec[k] = previous[k]


@_video_locked
def load_video_data_file():
    if not os.path.exists(VIDEO_DATA_FILE):
        return {"version":"1.0","source_file":"","imported_at":"","months":{},"summary":{}}
    with open(VIDEO_DATA_FILE, "r", encoding="utf-8") as f:
        text = f.read()
    try:
        return _ensure_video_project_uids(json.loads(text))
    except json.JSONDecodeError:
        # Recover from old non-atomic writes that left duplicated trailing JSON fragments.
        data, idx = json.JSONDecoder().raw_decode(text)
        trailing = text[idx:].strip()
        if trailing:
            bak_dir = os.path.join(VIDEO_DIR, "backups")
            os.makedirs(bak_dir, exist_ok=True)
            import shutil
            shutil.copy2(VIDEO_DATA_FILE, os.path.join(bak_dir, "video_schedule_corrupt_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json.bak"))
            save_video_data_file(data, backup=False)
            return data
        raise

@_video_locked
def save_video_data_file(data, backup=True, task_ack=None, task_feedback=None):
    # Reconcile against the persisted snapshot, not client-supplied acknowledgement fields.
    previous = {}
    if os.path.exists(VIDEO_DATA_FILE):
        with open(VIDEO_DATA_FILE, "r", encoding="utf-8") as f:
            try:
                previous = json.load(f)
            except json.JSONDecodeError:
                if backup:
                    raise
                # The legacy trailing-fragment recovery path will recreate metadata.
    _ensure_video_project_uids(data)
    hrpm_tasks.reconcile_tasks(data, previous)
    data['task_feedback_events'] = previous.get('task_feedback_events', [])
    if task_ack is not None:
        hrpm_tasks.confirm_task(data, *task_ack)
    if task_feedback is not None:
        hrpm_tasks.apply_feedback(data, *task_feedback)
    bak_dir = os.path.join(VIDEO_DIR, "backups")
    os.makedirs(bak_dir, exist_ok=True)
    if backup and os.path.exists(VIDEO_DATA_FILE):
        import shutil
        shutil.copy2(VIDEO_DATA_FILE, os.path.join(bak_dir, "video_schedule_data_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json.bak"))
    fd, tmp = tempfile.mkstemp(prefix=".video_schedule_", suffix=".tmp", dir=VIDEO_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(VIDEO_DATA_FILE):
            os.chmod(tmp, os.stat(VIDEO_DATA_FILE).st_mode & 0o777)
        os.replace(tmp, VIDEO_DATA_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@_video_locked
def _pull_eos_to_hrpm(proj, month):
    """把 EOS 项目拉入 HRPM 指定月（正式号关联，eos_id/project_no 跨月去重）。返回 (ok, msg)。"""
    project_no = (proj.get("id") or proj.get("pre") or "").strip()
    if not project_no:
        return False, "该项目尚未发号"
    if not os.path.exists(VIDEO_DATA_FILE):
        return False, "HRPM 暂无排期数据"
    vdata = load_video_data_file()
    months = vdata.setdefault("months", {})
    mdata = months.setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
    projects = mdata.setdefault("projects", [])
    key = proj.get("_key")
    for mk, _mdata in months.items():
        for _p in _mdata.get("projects", []):
            if (str(_p.get("project_no", "")).strip() == project_no
                    or (key is not None and str(key).strip() and str(_p.get("eos_id", "")) == str(key))):
                return True, "already"
    next_row = max([int(p.get("row", 0) or 0) for p in projects] + [7]) + 1
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    newp = {
        "row": next_row, "created_at": now_ts, "updated_at": now_ts,
        "name": proj.get("name", "") or proj.get("client", ""),
        "project_no": project_no,
        "type": proj.get("type", "") or "",
        "owner": "",
        "stage": "未排期",
        "priority": "普通",
        "amount": str(_pc_num(proj.get("money"))),
        "scope": "both",
        "timeline": [],
        "eos_id": str(key),
        "eos_client": proj.get("client", "") or "",
        "eos_sales": proj.get("sales", "") or "",
    }
    projects.append(newp)
    try:
        y, mo = [int(x) for x in month.split("-")]
        import calendar as _cal
        month_dates = [date(y, mo, d).isoformat() for d in range(1, _cal.monthrange(y, mo)[1] + 1)]
        existing_dates = set(mdata.get("dates", []))
        mdata["dates"] = sorted(existing_dates.union(month_dates))
    except Exception:
        pass
    save_video_data_file(vdata)
    return True, "ok"


VIDEO_DEFAULT_STAFF = [
    ("员工14", "全职"), ("员工19", "全职"), ("员工23", "全职"), ("员工32", "全职"),
    ("员工27", "兼职"), ("员工42", "兼职"), ("员工43", "兼职"), ("员工33", "全职"),
    ("员工44", "兼职"), ("员工41", "兼职"), ("员工45", "兼职"),

    ("员工01", "兼职"),
    ("员工07", "全职"),
    ("员工10", "全职"),
    ("员工46", "全职"),
    ("员工11", "全职"),
    ("员工13", "全职"),
    ("员工17", "全职"),
    ("员工18", "全职"),
    ("员工47", "全职"),
    ("员工26", "全职"),
    ("员工29", "全职"),
    ("员工35", "全职"),
    ("员工37", "全职")
]
VIDEO_DEPARTED = {"员工38", "员工23"}
VIDEO_TASK_CATEGORIES = ["拍摄", "剪辑", "包装", "平面"]
VIDEO_ROLE_OPTIONS = ["摄影师", "摄影学徒", "摄影助理", "剪辑师", "剪辑学徒", "剪辑助理", "包装师", "平面设计师", "文案", "经理", "影视灯光师"]
VIDEO_ROLE_ORDER = {
    "摄影师": ["员工16", "员工13", "员工26", "员工32", "员工14", "员工19", "员工27", "员工42", "员工43", "员工44", "员工41", "员工45"],
    "摄影学徒": [],
    "摄影助理": [],
    "剪辑师": ["员工37", "员工10", "员工07", "员工11", "员工48", "员工29", "员工33", "员工47", "员工46", "员工23"],
    "剪辑学徒": [],
    "包装师": ["员工17", "员工35", "员工01"],
    "平面设计师": ["员工18"],
    "文案": [],
    "经理": [],
    "影视灯光师": [],
    "剪辑助理": [],
}
VIDEO_NAME_ALIASES = {"员工13": "员工16", "员工48": "员工11"}

def _video_today():
    return date.today().isoformat()

def _video_task_category(text, old_kind=""):
    text = str(text or "")
    old_kind = str(old_kind or "")
    if old_kind in VIDEO_TASK_CATEGORIES:
        return old_kind
    if old_kind == "休假" or any(w in text for w in ("休", "病假", "请假", "法定假")):
        return "休假"
    if any(w in text for w in ("平面", "海报", "画册", "折页", "展板", "物料", "官网图", "合影", "LOGO", "logo", "Logo", "大屏", "标题", "设计")):
        return "平面"
    if any(w in text for w in ("包装", "AE", "ae", "特效", "片头", "片尾", "字幕包装", "版式")):
        return "包装"
    if any(w in text for w in ("剪辑", "修改", "调色", "粗剪", "精剪", "出片", "交片", "DEMO", "demo", "小样", "长片", "短片", "快剪")):
        return "剪辑"
    if any(w in text for w in ("拍摄", "补拍", "航拍", "勘景", "堪景", "选角", "会议", "采访", "手术", "门诊", "婚礼", "机位", "女方", "男方", "摇臂", "典礼")):
        return "拍摄"
    return old_kind if old_kind and old_kind not in ("后期", "其他") else "其他"

def _recompute_video_staff_member(staff):
    assignments = staff.setdefault("assignments", [])
    for a in assignments:
        a["kind"] = _video_task_category(a.get("content", ""), a.get("kind", ""))
        if a.get("project_row") and not a.get("project_name"):
            a["project_name"] = ""
    assignments.sort(key=lambda a: (str(a.get("date", "")), str(a.get("time", ""))))
    staff["assignment_count"] = len(assignments)
    staff["rest_count"] = len([a for a in assignments if a.get("kind") == "休假"])
    staff["busy_days"] = len({a.get("date") for a in assignments if a.get("kind") != "休假"})
    today = _video_today()
    today_items = [a for a in assignments if a.get("date") == today]
    future_items = [a for a in assignments if str(a.get("date", "")) >= today and a.get("kind") != "休假"]
    staff["today"] = today_items
    staff["next_assignment"] = future_items[0] if future_items else None
    staff["status"] = "休假" if today_items and all(a.get("kind") == "休假" for a in today_items) else ("忙碌" if today_items else ("待安排" if future_items else "空闲"))
    return staff

def _default_video_roles(name):
    roles = []
    for role, names in VIDEO_ROLE_ORDER.items():
        if name in names or VIDEO_NAME_ALIASES.get(name, name) in names:
            roles.append(role)
    if roles:
        return roles
    if "兼职" in name and "员工01" not in name:
        return ["摄影师"]
    return []

VIDEO_FAMILY = {
    "摄影师": 0, "摄影学徒": 0, "摄影助理": 0,
    "剪辑师": 1, "剪辑学徒": 1, "剪辑助理": 1,
    "包装师": 2, "平面设计师": 3, "文案": 4, "经理": 5, "影视灯光师": 6,
}

def _video_role_level(roles, employment):
    if employment == "兼职":
        return 2
    if any(r in ("摄影学徒", "剪辑学徒") for r in (roles or [])):
        return 1
    return 0

def _video_role_rank(name, profile=None):
    prof = profile or {}
    roles = prof.get("roles") or _default_video_roles(name)
    employment = prof.get("employment") or ("兼职" if "兼职" in name else ("已离职" if "已离职" in name else "全职"))
    role_priority = {r: i for i, r in enumerate(VIDEO_ROLE_OPTIONS)}
    best_role = min([role_priority.get(r, 99) for r in roles] or [99])
    best_role_name = VIDEO_ROLE_OPTIONS[best_role] if best_role < len(VIDEO_ROLE_OPTIONS) else ""
    family = VIDEO_FAMILY.get(best_role_name, 99)
    level = _video_role_level(roles, employment)
    order_list = VIDEO_ROLE_ORDER.get(best_role_name, [])
    canon = VIDEO_NAME_ALIASES.get(name, name)
    try:
        name_rank = order_list.index(canon)
    except ValueError:
        try:
            name_rank = order_list.index(name)
        except ValueError:
            name_rank = 500
    departed = 1 if employment == "已离职" else 0
    return (departed, family, level, name_rank, name)

def _ensure_video_staff_profile(data, name, employment="全职", create=True):
    profiles = data.setdefault("staff_profiles", {})
    if not create and name not in profiles:
        return None
    p = profiles.setdefault(name, {})
    p.setdefault("name", name)
    p.setdefault("employment", employment)
    p.setdefault("roles", _default_video_roles(name))
    p.setdefault("phone", "")
    p.setdefault("basic", "")
    p.setdefault("skills", "")
    p.setdefault("style", "")
    p.setdefault("address", "")
    p.setdefault("day_rate", "")
    p.setdefault("half_day_rate", "")
    p.setdefault("note", "")
    if "兼职" in name:
        p["employment"] = "兼职"
    if "已离职" in name:
        p["employment"] = "已离职"
    return p

def _ensure_video_defaults(data):
    months = data.setdefault("months", {})
    profiles = data.setdefault("staff_profiles", {})
    for mdata in months.values():
        staff = mdata.setdefault("staff", [])
        for s in staff:
            _ensure_video_staff_profile(data, s.get("name", ""), "兼职" if "兼职" in s.get("name", "") else ("已离职" if "已离职" in s.get("name", "") else "全职"), create=False)
            _recompute_video_staff_member(s)
        existing = {s.get("name") for s in staff}
        for name, employment in VIDEO_DEFAULT_STAFF:
            if name not in existing and name in profiles:
                staff.append({"name": name, "status": "空闲", "assignment_count": 0, "busy_days": 0, "rest_count": 0, "today": [], "next_assignment": None, "assignments": []})
                existing.add(name)
            if name in profiles:
                _ensure_video_staff_profile(data, name, employment)
        staff.sort(key=lambda x: _video_role_rank(x.get("name", ""), profiles.get(x.get("name", ""), {})))
    # Ensure top-level profiles for existing staff only (deleted profiles stay deleted)
    for name, employment in VIDEO_DEFAULT_STAFF:
        if name in profiles:
            _ensure_video_staff_profile(data, name, employment)
    return data

def _protected_video_import_months(old_data, new_data):
    protected = []
    for month in new_data.get("months", {}):
        old = old_data.get("months", {}).get(month, {})
        if (any(p.get("costs") or p.get("subtasks") or p.get("created_at") or p.get("updated_at") or any(t.get("link_id") or t.get("staff") for t in p.get("timeline", [])) for p in old.get("projects", []))
                or any(person.get("suspended") or any(a.get("source") in ("manual", "项目排期", "子任务排期") or a.get("link_id") or a.get("project_row") or a.get("subtask_id") is not None for a in person.get("assignments", [])) for person in old.get("staff", []))):
            protected.append(month)
    return sorted(protected)


def _enrich_video_links(data):
    _ensure_video_defaults(data)
    for month, mdata in data.get("months", {}).items():
        projects = mdata.get("projects", [])
        row_map = {str(p.get("row")): p for p in projects}
        name_map = {str(p.get("name", "")): p for p in projects if p.get("name")}
        for p in projects:
            p["staff_by_date"] = {}
        for s in mdata.get("staff", []):
            for a in s.get("assignments", []):
                prow = str(a.get("project_row", "") or "")
                proj = row_map.get(prow) if prow else None
                if not proj and not prow:
                    content = str(a.get("content", ""))
                    # conservative text match: longest project names first
                    for pname, pp in sorted(name_map.items(), key=lambda kv: len(kv[0]), reverse=True):
                        if pname and pname in content:
                            proj = pp; prow = str(pp.get("row")); break
                if proj:
                    a["project_row"] = int(prow) if prow.isdigit() else prow
                    a["project_name"] = proj.get("name", "")
                    _sbcontent = a.get("content", "")
                    if a.get("subtask_name"):
                        _sbcontent = (str(_sbcontent) + "·" + str(a.get("subtask_name"))).strip("·")
                    proj.setdefault("staff_by_date", {}).setdefault(a.get("date", ""), []).append({
                        "name": s.get("name", ""), "time": a.get("time", ""), "kind": a.get("kind", ""), "content": _sbcontent
                    })
    return data



def _valid_video_month_day(month, day):
    try:
        return date.fromisoformat(day).isoformat() == day and day[:7] == month
    except (ValueError, TypeError):
        return False


def _video_validate_timeline_move(mdata, row, timeline, old_day, subtask_id=None):
    """Reject an ambiguous linked move before changing any record."""
    seen = set()
    for node in timeline:
        if node.get("date") != old_day or not (node.get("staff") or node.get("link_id")):
            continue
        lid, name = node.get("link_id"), node.get("staff")
        if not lid or not isinstance(name, str) or not name or lid in seen:
            raise _VideoSyncConflict("关联排期不完整或重复，请先核对人员排期")
        seen.add(lid)
        hits = [(person, a) for person in mdata.get("staff", []) for a in person.get("assignments", []) if a.get("link_id") == lid]
        if len(hits) != 1:
            raise _VideoSyncConflict("关联人员排期不存在或重复，请先核对")
        person, a = hits[0]
        if person.get("name") != name or a.get("date") != old_day or str(a.get("project_row")) != str(row) or a.get("subtask_id") != subtask_id:
            raise _VideoSyncConflict("关联人员排期不一致，请先核对")


def _new_link_id():
    return secrets.token_hex(6)


def _upsert_project_timeline_node(proj, day, link_id, staff, start, end, kind, content):
    """按 link_id 幂等 upsert 项目时间线里的一条『关联员工』节点。"""
    tl = proj.setdefault("timeline", [])
    tl[:] = [t for t in tl if t.get("link_id") != link_id]
    tl.append({"date": day, "content": content, "staff": staff,
               "start": start, "end": end, "kind": kind or "拍摄", "link_id": link_id})


def _upsert_staff_assignment(person, day, link_id, start, end, kind, content, prow, pname, subtask_id=None, subtask_name=""):
    """按 link_id 幂等 upsert 人员排期里的一条『关联项目』任务；同时吸收同日同项目无 link_id 的旧记录。
    subtask_id 非空时标记为子任务排期(source=子任务排期)，且不吸收父层无 link_id 旧记录。"""
    person.setdefault("assignments", [])
    matches = [a for a in person["assignments"] if a.get("link_id") == link_id
               and a.get("date") == day and str(a.get("project_row")) == str(prow)
               and a.get("subtask_id") == subtask_id]
    previous = matches[0] if len(matches) == 1 else None
    kept = []
    for a in person["assignments"]:
        if a.get("link_id") == link_id:
            continue
        if subtask_id is None and not a.get("link_id") and a.get("date") == day and str(a.get("project_row", "") or "") == str(prow):
            continue  # 旧的无 link_id 记录视为同一条，升级为带 link_id（仅父层）
        kept.append(a)
    rec = {"date": day, "time": (start + "-" + end).strip("-"), "start": start, "end": end,
           "kind": kind or "拍摄", "content": content, "source": "项目排期",
           "project_row": (int(prow) if str(prow).isdigit() else prow),
           "project_name": pname, "link_id": link_id}
    if subtask_id is not None:
        rec["source"] = "子任务排期"
        rec["subtask_id"] = subtask_id
        rec["subtask_name"] = subtask_name
    _preserve_video_billing(rec, previous)
    kept.append(rec)
    person["assignments"] = kept


def _sync_staff_to_projects(vdata, month, day, name, old_day, new_day):
    """人员排期变动 → 同步到项目排期（双向联动）。删除旧 link、upsert 新 link。"""
    mdata = vdata.get("months", {}).get(month, {})
    projects = mdata.get("projects", [])
    old_links = {str(a.get("link_id") or ""): str(a.get("project_row", "") or "").strip()
                 for a in old_day if a.get("link_id") and str(a.get("project_row", "") or "").strip()}
    new_links = {str(a.get("link_id") or ""): str(a.get("project_row", "") or "").strip()
                 for a in new_day if a.get("link_id") and str(a.get("project_row", "") or "").strip()}
    for lid, prow in old_links.items():
        # link_id 仍被新排期使用且指向同一项目 → 保留旧节点；否则删除旧节点（含换项目残留）
        if lid in new_links and new_links[lid] == prow:
            continue
        proj = next((p for p in projects if str(p.get("row", "")) == prow), None)
        if proj:
            proj["timeline"][:] = [t for t in proj.setdefault("timeline", []) if t.get("link_id") != lid]
            _sync_video_project_dates(proj)
    for a in new_day:
        prow = str(a.get("project_row", "") or "").strip()
        if not prow:
            continue
        proj = next((p for p in projects if str(p.get("row", "")) == prow), None)
        if not proj:
            continue
        lid = str(a.get("link_id", "") or "").strip()
        if not lid:
            lid = _new_link_id()
            a["link_id"] = lid
        _upsert_project_timeline_node(proj, day, lid, name, a.get("start", ""), a.get("end", ""),
                                      a.get("kind", "拍摄"), a.get("content", ""))
        _sync_video_project_dates(proj)

def get_video_data_enriched():
    return _enrich_video_links(load_video_data_file())

def _scrub_video_amounts(vdata):
    """viewer/client 只读账号：抹掉所有金额/费率/隐私字段（金额收紧到管理层）。就地修改。"""
    # Public schedule fields are retained; strip known sensitive structured
    # fields everywhere, including assignments, today, next_assignment and subtasks.
    sensitive = {"amount", "custom_amount", "billing", "day_rate", "half_day_rate",
                 "note", "manual_note", "basic", "phone", "address"}
    def scrub(obj):
        if isinstance(obj, dict):
            for key in list(obj):
                if key in ("task_feedback", "task_feedback_events"):
                    obj.pop(key, None)
                elif key in sensitive:
                    obj[key] = ""
                elif key == "costs":
                    obj[key] = []
                else:
                    scrub(obj[key])
        elif isinstance(obj, list):
            for item in obj:
                scrub(item)
    scrub(vdata)
    return vdata

# Profile fields that live in client_profiles.json (not sales_funnel.json)
PROFILE_FIELDS = {"phone","wechat_id","location","background","occupation",
                  "preferences","relationships","tags","birthday","birthday_2",
                  "tier","source","churn_reasons"}

def load_client_profiles():
    try:
        with open(PROFILES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except: return {}

def load_staff_list():
    try:
        with open(STAFF_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except: return []

def load_data():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    # Merge client profiles
    profiles = load_client_profiles()
    for c in data.get("clients", []):
        name = c["name"]
        p = profiles.get(name, {})
        for k, v in p.items():
            c[k] = v
    # Merge staff list
    data["staff_list"] = load_staff_list()
    return data

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def save_client_profile(name, field, value):
    """Save a single field to client_profiles.json"""
    profiles = load_client_profiles()
    if name not in profiles:
        profiles[name] = {}
    profiles[name][field] = value
    with open(PROFILES_FILE, "w", encoding="utf-8") as f:
        json.dump(profiles, f, ensure_ascii=False, indent=2)

def save_client_profiles(name, updates):
    """Save multiple fields to client_profiles.json"""
    profiles = load_client_profiles()
    if name not in profiles:
        profiles[name] = {}
    for k, v in updates.items():
        profiles[name][k] = v
    with open(PROFILES_FILE, "w", encoding="utf-8") as f:
        json.dump(profiles, f, ensure_ascii=False, indent=2)

def save_staff_data(staff_list):
    """Persist staff_list to staff_list.json"""
    with open(STAFF_FILE, "w", encoding="utf-8") as f:
        json.dump(staff_list, f, ensure_ascii=False, indent=2)

def delete_client_profile(name):
    """Remove a client from client_profiles.json"""
    profiles = load_client_profiles()
    if name in profiles:
        del profiles[name]
        with open(PROFILES_FILE, "w", encoding="utf-8") as f:
            json.dump(profiles, f, ensure_ascii=False, indent=2)
def now_str():
    return datetime.now().strftime("%Y-%m-%dT%H:%M")
def today_str():
    return date.today().isoformat()

REVISIT_DAYS = {
    "初次接触": 3,
    "考虑中": 3,
    "已付款": 30,
    "已完成": 30,
    "流失": 999,
}
def aggregate_staff_locations(project):
    """Aggregate per-person time/location into a project-level location string"""
    ss = project.get("staff_schedule", {})
    if not ss:
        return project.get("location", "")
    parts = []
    for role_key, role_label in [("photographer_1", "主摄"), ("photographer_2", "副摄"), ("photographer_3", "三摄"), ("quick_editor", "快剪")]:
        name = project.get(role_key, "")
        if name and name in ss:
            s = ss[name]
            time_str = s.get("time", "")
            loc_str = s.get("location", "")
            if time_str or loc_str:
                parts.append(f"{role_label}{name}: {time_str} {loc_str}".strip())
    if parts:
        return " | ".join(parts)
    return project.get("location", "")

LOST_REASONS = ['价格太贵','风格不喜欢','选了其他家','预算不够','档期冲突','家人意见','联系不上','其他']
WEDDING_NODES = [{"name":"🎯 首轮联系","days_before":30},{"name":"📋 确认细节","days_before":15},{"name":"📞 电话回访","days_before":7},{"name":"✅ 最终确认","days_before":3}]

def suggested_revisit_date(stage, last_contact=None):
    days = REVISIT_DAYS.get(stage, 2)
    if days == 999: return ""
    base = date.today()
    if last_contact:
        try:
            lc = last_contact.split("T")[0]
            lcd = date.fromisoformat(lc)
            base = max(base, lcd)
        except: pass
    return (base + timedelta(days=days)).isoformat()

def get_activity_score(client):
    lcd = client.get("last_contact_date", "") or client.get("created_at", "")
    if not lcd: return "❄️"
    try:
        d = date.fromisoformat(lcd.split("T")[0])
        delta = (date.today() - d).days
        if delta <= 7: return "🔥"
        elif delta <= 14: return "✅"
        elif delta <= 30: return "💤"
        else: return "❄️"
    except: return "❄️"

# ─── Computed data ───

def compute_funnel(data):
    counts = {s: 0 for s in data["stages"]}
    for c in data["clients"]:
        for p in c.get("projects", []):
            s = p.get("stage", "初次接触")
            if s in counts: counts[s] += 1
    funnel = []; prev = None
    for s in data["stages"]:
        cnt = counts.get(s, 0)
        rate = round(cnt / prev * 100, 1) if prev and prev > 0 else (100.0 if cnt > 0 else 0.0)
        funnel.append({"stage": s, "count": cnt, "rate": rate})
        prev = cnt
    return funnel

def compute_forecast(data):
    """按实际收款金额计算：已签金额=所有预付款总和，跟进中金额=未付尾款总和"""
    signed = 0; pipeline = 0
    for c in data["clients"]:
        for p in c.get("projects", []):
            val_raw = p.get("value", 0) or c.get("total_value", 0)
            prep_raw = p.get("prepayment", 0)
            try: val = int(val_raw)
            except: val = 0
            try: prep = int(prep_raw)
            except: prep = 0
            # 已签金额 = 实际已收预付款
            signed += prep
            # 跟进中金额 = 未付尾款 (仅活跃客户，排除流失/已完成)
            st = p.get("stage", "")
            if st not in ("流失", "已完成"):
                remaining = max(0, val - prep)
                pipeline += remaining
    return {"pipeline_value": pipeline, "signed_value": signed, "estimated_close": round(pipeline * 0.35), "total_estimated": signed + round(pipeline * 0.35)}

def compute_suggestions(data):
    results = []; today = date.today()
    for c in data["clients"]:
        tier = c.get("tier", "B"); lc = c.get("last_contact_date", "")
        for p in c.get("projects", []):
            stage = p.get("stage", "初次接触")
            days = REVISIT_DAYS.get(stage, 2)
            if days == 999: continue
            sug = suggested_revisit_date(stage, lc)
            try:
                sd = date.fromisoformat(sug)
                overdue = max(0, (today - sd).days)
            except: overdue = 0
            results.append({"client": c["name"], "project": p["name"], "stage": stage,
                "tier": tier, "suggested_date": sug, "overdue_days": overdue, "is_overdue": overdue > 0})
    results.sort(key=lambda x: -x["overdue_days"])
    return results

def compute_wedding_countdown(wedding_date):
    if not wedding_date: return None
    try:
        wd = date.fromisoformat(wedding_date)
        delta = (wd - date.today()).days
        return {"days": delta, "date": wedding_date, "urgent": delta <= 30, "overdue": delta < 0}
    except: return None

def next_workday(d):
    """If d is Sunday (weekday 6), advance to Monday"""
    while d.weekday() == 6:
        d += timedelta(days=1)
    return d

def compute_auto_reminders(wedding_date):
    """婚礼前自动节点提醒 30/15/7/3天，周日顺延周一"""
    if not wedding_date: return []
    try:
        wd = date.fromisoformat(wedding_date)
        today = date.today()
        result = []
        for n in WEDDING_NODES:
            nd = next_workday(wd - timedelta(days=n["days_before"]))
            delta = (nd - today).days
            result.append({"name": n["name"], "date": nd.isoformat(), "days_until": delta, "is_overdue": delta < 0, "is_today": delta == 0, "days_before": n["days_before"]})
        return result
    except: return []

def compute_festival_list(data):
    """节日营销客户列表 — 当月重要节日 + 所有初次接触/考虑中客户作为营销对象"""
    today = date.today()
    month = today.month
    year = today.year
    # All festivals (static list + current month)
    all_festivals = [
        {"name": "元旦", "date": f"{year}-01-01", "offset_days": 15},
        {"name": "情人节", "date": f"{year}-02-14", "offset_days": 15},
        {"name": "女神节", "date": f"{year}-03-08", "offset_days": 10},
        {"name": "五一", "date": f"{year}-05-01", "offset_days": 15},
        {"name": "七夕", "date": f"{'2027' if month >= 8 else year}-08-04", "offset_days": 15},
        {"name": "国庆", "date": f"{year}-10-01", "offset_days": 15},
        {"name": "双十一", "date": f"{year}-11-11", "offset_days": 7},
        {"name": "圣诞", "date": f"{year}-12-25", "offset_days": 10},
        {"name": "春节", "date": "2027-02-17", "offset_days": 20},
    ]
    result = []
    for f in all_festivals:
        fd = date.fromisoformat(f["date"])
        # Only include current month or next 3 months
        month_diff = (fd.month - month) % 12
        if not (month_diff == 0 or month_diff == 1 or month_diff == 2 or month_diff == 3):
            continue
        start = fd - timedelta(days=f["offset_days"])
        end = fd + timedelta(days=3)
        clients = []
        intent_clients = []
        for c in data["clients"]:
            best_stage = "初次接触"
            for p in c.get("projects", []):
                s = p.get("stage", "初次接触")
                if s in data["stages"] and data["stages"].index(s) < data["stages"].index(best_stage):
                    best_stage = s
            # All 初次接触/考虑中 clients are marketing targets
            if best_stage in ("初次接触", "考虑中"):
                intent_clients.append(c["name"])
                continue
            # Wedding clients whose wedding date is near the festival
            wd = c.get("wedding_date", "")
            if wd:
                try:
                    cd = date.fromisoformat(wd)
                    if start <= cd <= end:
                        clients.append(c["name"])
                except: pass
        combined = list(set(clients + intent_clients))
        if combined:
            result.append({"festival": f["name"], "date": f["date"], "clients": combined, "intent_count": len(intent_clients)})
    return result

def compute_birthday_clients(data):
    """今天生日的客户 (supports both MM-DD and YYYY-MM-DD)"""
    today = date.today()
    md = today.strftime("%m-%d")
    result = []
    for c in data["clients"]:
        bd = c.get("birthday", "")
        if not bd:
            bd2 = c.get("birthday_2", "")
            if bd2 and (bd2[-5:] if len(bd2)>5 else bd2) == md:
                result.append(c)
            continue
        # Support both MM-DD and YYYY-MM-DD
        bd_check = bd[-5:] if len(bd) > 5 else bd
        if bd_check == md:
            result.append(c)
            continue
        # Also check birthday_2
        bd2 = c.get("birthday_2", "")
        if bd2:
            bd2_check = bd2[-5:] if len(bd2) > 5 else bd2
            if bd2_check == md:
                result.append(c)
    return result

def compute_overdue_a_warning(data):
    """A级客户超过7天未联系"""
    today = date.today()
    warnings = []
    for c in data["clients"]:
        if c.get("tier") != "A": continue
        lc = c.get("last_contact_date", "")
        if not lc:
            warnings.append({"client": c["name"], "days_since": 999, "urgent": True})
            continue
        try:
            d = date.fromisoformat(lc.split("T")[0])
            ds = (today - d).days
            if ds > 7:
                warnings.append({"client": c["name"], "days_since": ds, "urgent": ds > 14})
        except: pass
    return warnings

# ─── HTML Dashboard (embedded multi-page) ───

def build_dashboard_html():
    """Build the HTML string for the multi-page dashboard"""
    # Read the HTML from the dashboard file - it's already written as a complete file
    if os.path.exists(DASHBOARD_FILE):
        with open(DASHBOARD_FILE, "r", encoding="utf-8") as f:
            return f.read()
    return "<html><body>Dashboard not found</body></html>"

# ─── HTTP Handler ───

class CRMHandler(BaseHTTPRequestHandler):

    def _session_info(self):
        """从统一 session cookie 反查当前登录用户，返回 {"name","role"} 或 None"""
        cookie = self.headers.get("Cookie", "")
        for c in cookie.split(";"):
            c = c.strip()
            if c.startswith("session="):
                tok = c[8:]
                return sessions.get(tok)
        return None

    def _is_admin(self):
        info = self._session_info()
        return bool(info and info.get("role") == "admin")

    def _is_user_manager(self):
        """用户管理（增删账号/改权限/重置密码）仅员工34+员工12可操作"""
        info = self._session_info()
        return bool(info and info.get("name") in ("员工34", "员工12"))

    def _can_cheka(self):
        """契卡档案访问：员工34+员工12+员工06"""
        info = self._session_info()
        return bool(info and info.get("name") in ("员工34", "员工12", "员工06"))

    def _check_auth(self):
        """统一账号体系：只认 session cookie（已删 admin Basic Auth 超管后门，兜底走高管Hermes直改库）"""
        return self._session_info() is not None

    def _check_video_auth(self):
        """Authentication only; authorization is checked separately."""
        return self._session_info() is not None

    def _can_access_video(self):
        info = self._session_info() or {}
        if info.get("role") == "admin" and info.get("name"):
            return True
        if info.get("role") != "viewer":
            return False
        return hrpm_staff.can_access(load_video_data_file(), info)

    def _check_hospital_auth(self):
        """医院账号运营发布台账独立 Cookie 验证；不复用婚礼CRM/HRPM密码。"""
        cookie = self.headers.get("Cookie", "")
        for c in cookie.split(";"):
            c = c.strip()
            if c.startswith("hospital_token="):
                tok = c.split("=", 1)[1]
                if tok in hospital_active_tokens:
                    return True
        return False

    def _check_eos_auth(self):
        """恩万传媒一体化运营平台(EOS)：走统一账号体系"""
        return self._session_info() is not None

    def _do_unified_login(self, user, pw, target):
        """统一登录：验证姓名+密码，发 session，首次登录强制跳改密页；连续失败锁定防爆破"""
        import time as _t
        u = _load_users()
        rec = u["users"].get(user)
        # 锁定检查
        lk = login_fails.get(user)
        if lk and lk.get("locked_until", 0) > _t.time():
            wait = int(lk["locked_until"] - _t.time())
            self.send_response(302)
            self.send_header("Location", target + "?e=" + quote(f"尝试次数过多，账号已临时锁定，请 {max(1, wait // 60)} 分钟后再试"))
            self.end_headers()
            return
        ok = False
        if rec and rec.get("enabled", True) and rec.get("pw_hash") == _hash_pw(u["salt"], pw):
            ok = True
        if ok:
            login_fails.pop(user, None)  # 成功清空失败计数
            tok = secrets.token_hex(32)
            sessions[tok] = {"name": user, "role": rec.get("role", "viewer")}
            _save_sessions()
            if rec.get("must_change"):
                self.send_response(302)
                self.send_header("Set-Cookie", f"session={tok}; Path=/; Max-Age=15552000; SameSite=Lax")
                self.send_header("Location", "/change-password")
                self.end_headers()
            else:
                self.send_response(302)
                self.send_header("Set-Cookie", f"session={tok}; Path=/; Max-Age=15552000; SameSite=Lax")
                self.send_header("Location", target)
                self.end_headers()
        else:
            cur = login_fails.get(user, {"count": 0, "locked_until": 0})
            cur["count"] = cur.get("count", 0) + 1
            if cur["count"] >= MAX_LOGIN_FAILS:
                cur["locked_until"] = _t.time() + LOGIN_LOCK_SECONDS
                cur["count"] = 0
            login_fails[user] = cur
            self.send_response(302)
            self.send_header("Location", target + "?e=" + quote("姓名或密码错误，或账号已停用"))
            self.end_headers()

    CHANGE_PW_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>修改密码 · 恩万平台</title>
<style>
:root{--blue:#0071E3;--line:#E8E8ED;--bg:#FFFFFF;--text:#1D1D1F;--muted:#86868B;--red:#FF3B30}
*{box-sizing:border-box;margin:0;padding:0}body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;background:#F5F5F7;min-height:100vh;display:flex;align-items:center;justify-content:center;color:var(--text)}
.card{width:min(420px,92vw);background:var(--bg);border:1px solid var(--line);border-radius:18px;padding:36px 32px}
h1{font-size:20px;font-weight:700;letter-spacing:-.3px}.sub{color:var(--muted);font-size:13px;margin-top:6px;line-height:1.5}
.f{margin-top:18px}label{display:block;font-size:13px;font-weight:600;margin-bottom:6px}input{width:100%;height:44px;border:1px solid var(--line);border-radius:10px;padding:0 14px;font-size:15px;outline:none}input:focus{border-color:var(--blue);box-shadow:0 0 0 3px rgba(0,113,227,.12)}
.hint{font-size:12px;color:var(--muted);margin-top:8px;line-height:1.6}
.btn{width:100%;height:46px;border:0;border-radius:10px;background:var(--blue);color:#fff;font-weight:600;font-size:16px;margin-top:22px;cursor:pointer}.btn:disabled{opacity:.5;cursor:not-allowed}
.err{color:var(--red);font-size:13px;margin-top:12px;display:none}
</style></head><body>
<div class="card">
<h1>首次登录 · 请修改密码</h1>
<div class="sub">你好，<b>__NAME__</b>。请设置一个只有你自己知道的新密码（≥8位，须含大写字母、小写字母、数字、特殊字符各至少一个）。</div>
<div id="err" class="err">__ERR__</div>
<div class="f"><label>新密码</label><input type="password" id="pw1" placeholder="输入新密码"></div>
<div class="f"><label>确认新密码</label><input type="password" id="pw2" placeholder="再次输入"></div>
<div class="hint">包含：大写 A-Z · 小写 a-z · 数字 0-9 · 特殊符号（如 ! @ # $ %）</div>
<button class="btn" onclick="submitPw()">确认修改</button>
</div>
<script>
function submitPw(){
  var p1=document.getElementById('pw1').value, p2=document.getElementById('pw2').value;
  var err=document.getElementById('err');
  if(p1.length<8){err.style.display='block';err.textContent='密码至少 8 位';return}
  if(!/[a-z]/.test(p1)||!/[A-Z]/.test(p1)||!/[0-9]/.test(p1)||!/[^A-Za-z0-9]/.test(p1)){err.style.display='block';err.textContent='须含大写字母+小写字母+数字+特殊字符';return}
  if(p1!==p2){err.style.display='block';err.textContent='两次输入不一致';return}
  fetch('/change-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({new_pw:p1})})
  .then(function(r){return r.json()}).then(function(d){
    if(d.success){location.href='/'}else{err.style.display='block';err.textContent=d.error||'修改失败'}
  }).catch(function(){err.style.display='block';err.textContent='网络错误，请重试'});
}
</script><style>.portal-back-fab{position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:2147483000;padding:10px 22px;border-radius:24px;background:#1c3455;color:#fff;text-decoration:none;font-size:15px;font-weight:600;box-shadow:0 4px 14px rgba(0,0,0,.32);white-space:nowrap}</style>
<a href="/" class="portal-back-fab">← 返回工作台</a></body></html>"""

    USERS_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>用户管理 · 恩万平台</title>
<style>
:root{--blue:#0071E3;--line:#E8E8ED;--bg:#FFFFFF;--text:#1D1D1F;--muted:#86868B;--red:#FF3B30;--green:#34C759}
*{box-sizing:border-box;margin:0;padding:0}body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;background:#F5F5F7;min-height:100vh;color:var(--text);padding:32px 16px}
.wrap{max-width:760px;margin:0 auto}h1{font-size:22px;font-weight:700;letter-spacing:-.3px}.sub{color:var(--muted);font-size:13px;margin-top:4px}
.card{background:var(--bg);border:1px solid var(--line);border-radius:16px;padding:24px;margin-top:20px}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:12px 10px;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600;font-size:12px}
.tag{display:inline-block;padding:2px 10px;border-radius:20px;font-size:12px}.admin{background:#E8F1FE;color:var(--blue)}.viewer{background:#E8E8ED;color:var(--muted)}.on{background:#E6F9EC;color:var(--green)}.off{background:#FDE8E6;color:var(--red)}
button.op{border:0;background:none;color:var(--blue);font-size:13px;cursor:pointer;padding:4px 8px;border-radius:8px}button.op:hover{background:#F0F7FF}button.op.danger{color:var(--red)}
.add{display:flex;gap:10px;margin-top:18px;flex-wrap:wrap}input,select{height:42px;border:1px solid var(--line);border-radius:10px;padding:0 12px;font-size:14px;outline:none}input:focus,select:focus{border-color:var(--blue)}
#genPw{width:100%;margin-top:14px;padding:14px;background:#E6F9EC;border:1px solid #B8E6C6;border-radius:10px;font-size:14px;display:none;word-break:break-all}
#genPw b{color:#1D8F3E;font-size:18px;letter-spacing:1px}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.35);display:none;align-items:center;justify-content:center;z-index:99}
.modal .box{background:#fff;border-radius:16px;padding:28px;width:min(360px,90vw)}
.modal h3{font-size:17px}.modal p{margin-top:10px;font-size:14px;color:var(--muted);line-height:1.6}
.modal .pw{font-size:22px;font-weight:700;color:#1D8F3E;letter-spacing:2px;margin-top:14px;padding:14px;background:#F0FAF2;border-radius:10px;text-align:center}
.modal .ok{width:100%;margin-top:18px;height:42px;border:0;border-radius:10px;background:var(--blue);color:#fff;font-weight:600;cursor:pointer}
</style></head><body>
<div class="wrap">
<h1>用户管理</h1>
<div class="sub">账号即姓名。管理员可编辑，员工只读。密码由管理员设置（缩写+生日+特殊符号），员工无法自行修改。</div>
<div class="card">
<table><thead><tr><th>姓名</th><th>职位</th><th>角色</th><th>可见模块</th><th>状态</th><th>操作</th></tr></thead>
<tbody id="tbody"></tbody></table>
<div class="add">
<input id="newName" placeholder="员工中文姓名" style="flex:1;min-width:140px">
<select id="newRole"><option value="viewer">只读（员工）</option><option value="admin">可编辑（管理者）</option><option value="client">甲方（外部客户）</option></select>
<select id="newDept"><option value="">职位（可选）</option><option>管理层</option><option>剪辑后期新媒体</option><option>摄影部</option><option>财务部</option><option>商务部</option><option>甲方</option><option>兼职</option><option>活动部</option></select>
<button class="op" style="background:var(--blue);color:#fff;padding:10px 18px;border-radius:10px" onclick="addUser()">添加账号</button>
</div>
<div id="genPw">已生成随机初始密码：<b id="genPwVal"></b><br><span style="font-size:12px;color:var(--muted)">请私下告知该员工，勿在群聊发送。员工首次登录后会被强制改密。</span></div>
</div>
</div>
<div class="modal" id="modal"><div class="box"><h3>随机初始密码</h3><p>已为 <b id="mName"></b> 创建账号，请把下面的密码私下发给他：</p><div class="pw" id="mPw"></div><button class="ok" onclick="closeModal()">我已记下</button></div></div>
<div class="modal" id="permModal"><div class="box" style="width:min(480px,92vw)"><h3>权限配置 · <span id="pName"></span></h3><div id="permList" style="max-height:55vh;overflow:auto;margin-top:14px"></div><div style="display:flex;gap:10px;margin-top:16px"><button class="ok" style="flex:1" onclick="savePerms()">保存</button><button class="op" style="flex:1" onclick="document.getElementById('permModal').style.display='none'">取消</button></div></div></div>
<script>
function loadUsers(){
  fetch('/api/users/list').then(function(r){return r.json()}).then(function(d){
    var t=document.getElementById('tbody'),html='';
    (d.users||[]).forEach(function(u){
      var role=u.role==='admin'?'<span class="tag admin">可编辑</span>':(u.role==='client'?'<span class="tag client">甲方</span>':'<span class="tag viewer">只读</span>');
      var st=u.enabled?'<span class="tag on">启用</span>':'<span class="tag off">停用</span>';
      var chg=u.must_change?' · <span style="color:#FF9500;font-size:12px">待改密</span>':'';
      var deptSel='<select onchange="setDept(\\''+esc(u.name)+'\\',this.value)" style="height:30px;font-size:12px;border:1px solid #E8E8ED;border-radius:8px;padding:0 6px;max-width:110px">';
      deptSel+='<option value="">未设置</option>';
      DEPTS.forEach(function(d){deptSel+='<option value="'+d+'"'+(u.department===d?' selected':'')+'>'+d+'</option>';});
      deptSel+='</select>';
      var vis=(u.visible||[]).join('、')+(u.readonly&&u.readonly.length?' <span style="color:#86868B;font-size:12px">(只读:'+u.readonly.join('、')+')</span>':'');
      if(!vis)vis='<span style="color:#c8c8c8;font-size:12px">—</span>';
      html+='<tr><td>'+esc(u.name)+chg+'</td><td>'+deptSel+'</td><td>'+role+'</td><td style="font-size:12px;color:#666;max-width:280px">'+vis+'</td><td>'+st+'</td><td>'
        +(u.name===CUR?'<span style="color:#c8c8c8;font-size:12px">当前</span>':(
          '<button class="op" onclick="toggleUser(\\''+esc(u.name)+'\\')">'+(u.enabled?'停用':'启用')+'</button>'
          +'<button class="op" onclick="resetPw(\\''+esc(u.name)+'\\')">重置密码</button>'
          +'<button class="op" onclick="editPerms(\\''+esc(u.name)+'\\')">权限</button>'
          +'<button class="op danger" onclick="delUser(\\''+esc(u.name)+'\\')">删除</button>'))
        +'</td></tr>';
    });
    t.innerHTML=html;
  });
}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/'/g,'&#39;')}
function addUser(){
  var n=document.getElementById('newName').value.trim(),r=document.getElementById('newRole').value,dept=document.getElementById('newDept').value;
  if(!n){alert('请输入姓名');return}
  var p=prompt('输入 '+n+' 的初始密码（缩写+生日+特殊符号）');
  if(!p){return}
  fetch('/api/users/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:n,role:r,department:dept,password:p})})
  .then(function(x){return x.json()}).then(function(d){
    if(d.error){alert(d.error);return}
    alert('已为 '+n+' 设置密码');
    document.getElementById('newName').value='';loadUsers();
  });
}
function closeModal(){document.getElementById('modal').style.display='none'}
function toggleUser(n){if(!confirm('确认'+('切换该账号状态')+'？'))return;act('toggle',n)}
function resetPw(n){var p=prompt('为 '+n+' 设置新密码（缩写+生日+特殊符号），员工无法自行修改');if(!p){return}if(!confirm('确认将 '+n+' 的密码改为你输入的密码？'))return;fetch('/api/users/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'reset',name:n,new_pw:p})}).then(function(x){return x.json()}).then(function(d){if(d.error){alert(d.error)}else{alert('已重置 '+n+' 的密码');loadUsers()}})}
function delUser(n){if(!confirm('确认删除账号 '+n+' ？删除后该员工无法登录。'))return;act('delete',n)}
function act(a,n){fetch('/api/users/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:a,name:n})}).then(function(x){return x.json()}).then(function(d){if(d.error){alert(d.error)}else{loadUsers()}})}
var CUR=__CUR__;
var MODS=__MODULES__;
var DEPTS=['管理层','剪辑后期新媒体','摄影部','财务部','商务部','甲方','兼职','活动部'];
function setDept(n,dept){
  fetch('/api/users/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'set-dept',name:n,department:dept})})
  .then(function(x){return x.json()}).then(function(d){if(d.error){alert(d.error);loadUsers();}});
}
var curPermName='';
function editPerms(n){
  curPermName=n;
  document.getElementById('pName').innerText=n;
  fetch('/api/users/permissions?name='+encodeURIComponent(n)).then(function(r){return r.json()}).then(function(d){
    var p=d.permissions||{},html='';
    MODS.forEach(function(m){
      var v=p[m.key]||'rw';
      html+='<div style="display:flex;align-items:center;justify-content:space-between;padding:9px 0;border-bottom:1px solid #E8E8ED"><span style="font-size:14px">'+esc(m.name)+'</span><select id="pm_'+m.key+'"><option value="hidden"'+(v==='hidden'?' selected':'')+'>不可见</option><option value="r"'+(v==='r'?' selected':'')+'>可读不可改</option><option value="rw"'+(v==='rw'?' selected':'')+'>可读可改</option></select></div>';
    });
    document.getElementById('permList').innerHTML=html;
    document.getElementById('permModal').style.display='flex';
  });
}
function savePerms(){
  var perms={};
  MODS.forEach(function(m){perms[m.key]=document.getElementById('pm_'+m.key).value;});
  fetch('/api/users/permissions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:curPermName,permissions:perms})}).then(function(r){return r.json()}).then(function(d){
    if(d.error){alert(d.error);return}
    document.getElementById('permModal').style.display='none';
    alert('已保存 '+curPermName+' 的权限');
  });
}
loadUsers();
</script><style>.portal-back-fab{position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:2147483000;padding:10px 22px;border-radius:24px;background:#1c3455;color:#fff;text-decoration:none;font-size:15px;font-weight:600;box-shadow:0 4px 14px rgba(0,0,0,.32);white-space:nowrap}</style>
<a href="/" class="portal-back-fab">← 返回工作台</a></body></html>"""

    def _send_change_pw_page(self):
        info = self._session_info() or {}
        name = info.get("name", "")
        html = self.CHANGE_PW_PAGE_HTML.replace("__NAME__", name).replace("__ERR__", "")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def _send_users_page(self):
        info = self._session_info() or {}
        mods = [{"key": m[0], "name": m[1]} for m in self.MODULES if m[0] != "cheka"]
        html = (self.USERS_PAGE_HTML.replace("__CUR__", json.dumps(info.get("name", "")))
                .replace("__MODULES__", json.dumps(mods, ensure_ascii=False)))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    EOS_PORTAL_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="/static/favicon-32.png">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="manifest" href="/static/manifest.json">
<meta name="apple-mobile-web-app-title" content="恩万工作台">
<meta name="theme-color" content="#FFFFFF">
<title>恩万工作台</title>
<script>(function(){try{if(location.search.indexOf("v=")<0){var v=Date.now().toString(36);location.replace(location.pathname+"?v="+v+location.hash)}}catch(e){}})()</script>
<style>
:root{--blue:#0071E3;--line:#E8E8ED;--text:#1D1D1F;--muted:#86868B}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'SF Pro Display','PingFang SC','Microsoft YaHei',sans-serif;background:#FFFFFF;min-height:100vh;color:#1D1D1F;-webkit-font-smoothing:antialiased}
.top{background:#fff;border-bottom:1px solid #E8E8ED;padding:0 24px;height:60px;display:flex;align-items:center;justify-content:space-between;position:sticky;top:0}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:17px;letter-spacing:-.3px;color:#1D1D1F}
.brand .brand-logo{height:30px;width:auto;display:block}
.user{display:flex;align-items:center;gap:12px;font-size:14px;color:rgba(0,0,0,.65)}
.user .tag{padding:2px 10px;border-radius:20px;font-size:12px;background:#F0F0F3;color:#1D1D1F}
.user a{color:#0071E3;text-decoration:none;font-size:13px}
.wrap{max-width:960px;margin:0 auto;padding:40px 24px}
h1{font-size:28px;font-weight:800;letter-spacing:-.5px;color:#1D1D1F}
.sub{color:rgba(0,0,0,.55);font-size:14px;margin-top:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:26px 12px;margin-top:36px}
.card{background:transparent;border:none;padding:0;text-decoration:none;color:var(--text);transition:transform .15s;display:flex;flex-direction:column;align-items:center;text-align:center}
.card:hover{transform:translateY(-3px) scale(1.04)}
.card .icon{width:96px;height:96px;border-radius:24px;object-fit:cover;margin-bottom:10px;display:block;box-shadow:0 2px 10px rgba(0,0,0,.12)}
.card .t{font-weight:600;font-size:13px;letter-spacing:-.2px;color:#1D1D1F;line-height:1.3}
.card .d{display:none}
.foot{text-align:center;color:rgba(0,0,0,.45);font-size:12px;margin-top:48px;padding-bottom:32px}
@media(max-width:600px){.wrap{padding:24px 16px}.grid{grid-template-columns:repeat(auto-fill,minmax(88px,1fr));gap:22px 10px}.card .icon{width:84px;height:84px;border-radius:20px}}
</style></head><body>
<div class="top">
<div class="brand"><img class="brand-logo" src="/static/logo.png" alt="恩万传媒"><span>恩万工作台</span></div>
<div class="user"><span>__NAME__</span><span class="tag">__ROLE__</span><a href="/logout">退出</a></div>
</div>
<div class="wrap">
<h1>你好，__NAME__</h1>
<div class="sub">选择一个模块开始工作</div>
<div class="grid">__MODULES__</div>
</div>
<div class="foot">恩万文化传媒 · 一体化运营平台</div>
<script>(function(){function g(n){var m=document.cookie.match(new RegExp('(?:^|; )'+n+'=([^;]*)'));return m?m[1]:null}var K='enwan_session',t=g('session');if(t){try{localStorage.setItem(K,t)}catch(e){}}else{var s=null;try{s=localStorage.getItem(K)}catch(e){}if(s){document.cookie='session='+s+'; Path=/; Max-Age=15552000; SameSite=Lax';location.reload()}}})()</script>
<style>
#hrf{position:fixed;right:16px;bottom:20px;z-index:99999;display:flex;align-items:center;gap:6px;padding:11px 18px;border-radius:24px;border:1px solid #E8E8ED;background:#fff;color:#0071E3;font-size:14px;font-weight:600;font-family:inherit;box-shadow:0 6px 20px rgba(0,0,0,.14);cursor:pointer;-webkit-tap-highlight-color:transparent}
#hrf:active{background:#F5F5F7;transform:scale(.97)}
#hrf.busy{color:#86868B}
</style>
<button id="hrf" type="button" onclick="hardRefresh()"><span>⟳</span><span>刷新</span></button>
<script>
async function hardRefresh(){
  var b=document.getElementById('hrf');
  if(b){b.classList.add('busy');b.querySelector('span:last-child').textContent='刷新中';}
  try{if('caches' in window){var ks=await caches.keys();await Promise.all(ks.map(function(k){return caches.delete(k);}));}}catch(e){}
  try{if(navigator.serviceWorker){var rs=await navigator.serviceWorker.getRegistrations();for(var i=0;i<rs.length;i++){await rs[i].unregister();}}}catch(e){}
  try{if('storage' in navigator&&navigator.storage&&navigator.storage.persist){};}catch(e){}
  try{sessionStorage.clear();}catch(e){}
  var u=location.pathname+'?v='+Date.now().toString(36)+location.hash;
  location.replace(u);
}
</script>
</body></html>"""

    CHEKA_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>契卡</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'PingFang SC',sans-serif;background:#fff;color:#1d1d1f;min-height:100vh;-webkit-font-smoothing:antialiased}
.top{background:#fff;border-bottom:1px solid #E8E8ED;padding:0 24px;height:56px;display:flex;align-items:center;justify-content:space-between}
.top .t{font-weight:700;font-size:16px}.top a{color:#0071E3;text-decoration:none;font-size:13px}
.wrap{max-width:1000px;margin:0 auto;padding:24px}
.layout{display:flex;gap:20px;align-items:flex-start}
.list{width:160px;flex-shrink:0;display:flex;flex-direction:column;gap:6px}
.list a{display:block;padding:10px 14px;border:1px solid #E8E8ED;border-radius:10px;color:#1d1d1f;text-decoration:none;font-size:14px}
.list a:hover{border-color:#0071E3}
.content{flex:1;min-width:0}
.stat{background:#f5f5f7;border:1px solid #E8E8ED;border-radius:12px;padding:14px 16px;margin-bottom:16px}
.stat-title{font-weight:700;font-size:15px;margin-bottom:6px}
.stat-line{font-size:13px;color:#3a3a3c;line-height:1.7}
.person{margin-bottom:18px}
.person-name{font-weight:700;font-size:14px;padding:7px 12px;background:#eef4ff;border-radius:8px;margin-bottom:8px}
.msg{font-size:13px;line-height:1.6;padding:4px 0;border-bottom:1px solid #f0f0f2;word-break:break-word}
.msg .t{color:#86868b;font-size:12px;margin-right:6px}
.msg .n{font-weight:600}
.msg.usr .n{color:#0071E3}
.msg.asst .n{color:#34a853}
.report{font-size:13px;line-height:1.7;background:#fff;border:1px solid #E8E8ED;border-radius:10px;padding:14px}
.empty{color:#86868b;font-size:14px}
</style></head><body>
<div class="top"><div class="t">契卡档案</div><a href="/">← 返回工作台</a></div>
<div class="wrap"><div class="layout">
<div class="list">__DATES__</div>
<div class="content">__BODY__</div>
</div></div>
<style>.portal-back-fab{position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:2147483000;padding:10px 22px;border-radius:24px;background:#1c3455;color:#fff;text-decoration:none;font-size:15px;font-weight:600;box-shadow:0 4px 14px rgba(0,0,0,.32);white-space:nowrap}</style>
<a href="/" class="portal-back-fab">← 返回工作台</a></body></html>"""

    def _cheka_page(self):
        from html import escape
        from collections import Counter
        dates = _cheka_list()
        qs = parse_qs(urlparse(self.path).query)
        d = qs.get("d", [""])[0]
        dates_html = ""
        for dt in dates:
            label = str(int(dt[4:6])) + "月" + str(int(dt[6:8])) + "日"
            dates_html += '<a href="/cheka?d=%s">%s</a>' % (dt, label)
        if not dates_html:
            dates_html = '<div class="empty">暂无存档</div>'
        body_html = '<div class="empty">点左侧日期查看</div>'
        if d:
            try:
                data = _cheka_decrypt(d)
                conversation = data.get("conversation", [])
                report = data.get("report", "")
                user_msgs = [m for m in conversation if m["role"] == "user"]
                asst_msgs = [m for m in conversation if m["role"] == "assistant"]
                person_counts = Counter(m["owner"] for m in user_msgs)
                by_person = {}
                for m in conversation:
                    by_person.setdefault(m["owner"], []).append(m)
                ordered = sorted(by_person.keys(), key=lambda p: -sum(1 for x in by_person[p] if x["role"] == "user"))
                label = data["date"][:4] + "年" + str(int(data["date"][4:6])) + "月" + str(int(data["date"][6:8])) + "日"
                parts = []
                parts.append('<div class="stat"><div class="stat-title">%s 统计</div>' % escape(label))
                parts.append('<div class="stat-line">员工消息 <b>%d</b> 条 · 助手回复 <b>%d</b> 条 · 参与 <b>%d</b> 人</div>' % (len(user_msgs), len(asst_msgs), len(person_counts)))
                if person_counts:
                    top = " · ".join('%s %d' % (p, c) for p, c in person_counts.most_common())
                    parts.append('<div class="stat-line">' + escape(top) + '</div>')
                parts.append('</div>')
                for p in ordered:
                    msgs = by_person[p]
                    uc = sum(1 for x in msgs if x["role"] == "user")
                    parts.append('<div class="person"><div class="person-name">%s（%d条）</div>' % (escape(p), uc))
                    for m in msgs:
                        speaker = "恩万助手" if m["role"] == "assistant" else p
                        cls = "asst" if m["role"] == "assistant" else "usr"
                        parts.append('<div class="msg %s"><span class="t">%s</span><span class="n">%s</span>：%s</div>' % (cls, escape(m["time"]), escape(speaker), escape(m["content"])))
                    parts.append('</div>')
                if report:
                    parts.append('<div class="person"><div class="person-name">日报</div><div class="report">%s</div></div>' % escape(report).replace("\n", "<br>"))
                body_html = "".join(parts)
            except Exception:
                body_html = '<div class="empty">没有这个日期的存档</div>'
        html = self.CHEKA_PAGE_HTML.replace("__DATES__", dates_html).replace("__BODY__", body_html)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))



    MODULES = [
        ("add-home", "添加到手机桌面", "/static/add-to-home.html", "/static/icon-192.png", "点一下就能打开工作台 · 苹果安卓都有步骤"),
        ("project-center", "EOS·项目运营", "/project-center", "/static/logo-project.png", "立项审批、财务发号、费用报销"),
        ("video-schedule", "HRPM·视频部", "/video-schedule", "/static/logo-hrpm.png", "项目人员一体化排期管理"),
        ("petro", "石化任务发布", "/petro", "/static/logo-petro.png", "甲方发布拍摄任务、接单排期"),
        ("cai1", "采一任务发布", "/cai1", "/static/logo-cai1.png", "采油一厂拍摄任务发布、接单同步HRPM"),
        ("cai4", "采四任务发布", "/cai4", "/static/logo-cai4.png", "采油四厂拍摄任务发布、接单同步HRPM"),
        ("hospital-publish", "医院发布台账", "/hospital-publish", "/static/hospital-icon-192.png", "两家医院账号发布记录与统计"),
        ("venue", "场地档案", "/venue", "/static/logo-venue.png", "常用场地尺寸、设备清单与案例参考"),
        ("qicai", "器材出入库", "/qicai2/", "/static/logo-qicai.png", "器材登记与借还管理"),
        ("laowu", "劳务工时", "/laowu/", "/static/logo-laowu.png", "外包劳务工时填报与工资统计"),
        ("laowu-admin", "劳务后台", "/laowu/admin", "/static/logo-laowu-admin.png", "劳务工时管理与工资统计"),
        ("wedding", "婚礼网页前端", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/wedding/", "/static/logo-wedding.png", "婚礼作品展示与咨询"),
        ("wedding-admin", "婚礼后台", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/wedding/admin", "/static/logo-wedding-admin.png", "婚礼作品管理"),
        ("wedding-checklist", "婚礼跟拍手册", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/shotlist/", "/static/logo-wedding-checklist.png", "婚礼跟拍必拍镜头清单"),
        ("shotlist-2", "婚礼拍摄手册 2.0", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/shotlist-v50/", "/static/logo-shotlist2.png", "摄影师现场必拍清单 · 全部/未拍/已拍筛选"),
        ("shotlist-2-admin", "婚礼手册后台 2.0", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/shotlist-v50/admin.html", "/static/logo-shotlist2-admin.png", "编辑必拍项与话术 · 发布后全公司同步"),
        ("todo", "待办清单", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/todo/", "/static/logo-todo.png", "个人云端待办，每人独立存档"),
        ("site", "公司官网前端", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/", "/static/logo-site.png", "恩万传媒官方网站"),
        ("site-admin", "官网后台", os.environ.get("HRPM_PORTAL_ORIGIN", "https://example.invalid").rstrip("/") + "/admin", "/static/logo-site-admin.png", "官网内容管理"),
        ("skills", "AI 技能", "/static/skills.html", "/static/logo-eos.png", "恩万 AI 能力清单"),
        ("common-tools", "常用软件", "/static/common-tools.html", "/static/logo-scene-cutter.png", "切片工具 · 硬盘扫描工具"),
        ("staff-roster", "员工档案", "/static/staff-roster.html", "/static/logo-staff.png", "按部门查通讯录 · 本人可看自己密码"),
        ("users", "用户管理", "/users", "/static/logo-users.png", "开通账号、分配权限"),
        ("cheka", "契卡", "/cheka", "/static/logo-cheka.png", "内部档案"),
    ]

    # 职位分类（8选1，用于恩万助手按部门分组发消息）
    DEPARTMENTS = ["管理层", "剪辑后期新媒体", "摄影部", "财务部", "商务部", "甲方", "兼职", "活动部"]

    def _send_portal(self):
        info = self._session_info() or {}
        name = info.get("name", "")
        role = info.get("role", "")
        is_admin = role == "admin"
        is_client = role == "client"
        role_txt = "甲方" if is_client else ("可编辑" if is_admin else "只读")

        def card(href, icon, t, d):
            if href.startswith("/qicai2"):
                try:
                    _v = time.strftime("%m%d%H%M", time.localtime(os.path.getmtime(os.path.expanduser("~/.hermes/qicai/server.py"))))
                    href = "/qicai2/?v=" + _v
                except Exception:
                    pass
            ext = href.startswith("http") or href.startswith("/qicai") or href.startswith("/laowu") or href.startswith("/wedding") or href.startswith("/birthday")
            target = ' target="_blank"' if ext else ''
            return ('<a href="%s" class="card"%s><img class="icon" src="%s" alt=""/><div class="t">%s</div><div class="d">%s</div></a>') % (href, target, icon, t, d)
        u = _load_users()
        rec = u["users"].get(name, {})
        perms = rec.get("permissions", {})
        modules = ""
        for key, t, href, icon, desc in self.MODULES:
            if key == "users" and name not in ("员工12", "员工34"):
                continue
            if key == "cheka" and name not in ("员工34", "员工12", "员工06"):
                continue
            if key == "shotlist-2-admin" and name not in SHOTLIST_ADMIN_USERS:
                continue
            if key in ("cai1", "cai4") and name not in TASK_PLATFORM_USERS:
                continue
            if is_client and key != "petro":
                continue
            if perms.get(key, "rw") == "hidden":
                continue
            modules += card(href, icon, t, desc)
        html = (self.EOS_PORTAL_HTML.replace("__NAME__", name)
                .replace("__ROLE__", role_txt).replace("__MODULES__", modules))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    HOSPITAL_LOGIN_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>医院账号运营发布台账 · 登录</title>
<link rel="icon" type="image/png" href="/static/hospital-favicon-32.png">
<link rel="apple-touch-icon" href="/static/hospital-apple-touch-icon.png">
<link rel="manifest" href="/static/hospital-manifest.json">
<style>
:root{--primary:#1677ff;--primary2:#0958d9;--bg:#f5f7fb;--text:#172033;--muted:#667085;--line:#dbe3ee}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#eaf3ff,#f7fbff);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:var(--text)}
.login{width:min(430px,92vw);background:rgba(255,255,255,.94);border:1px solid var(--line);border-radius:22px;box-shadow:0 20px 60px rgba(16,24,40,.12);padding:34px}
.logo{display:flex;align-items:center;gap:12px;margin-bottom:20px}.logo-icon{width:48px;height:48px;border-radius:16px;background:linear-gradient(135deg,var(--primary),#22a6f2);display:flex;align-items:center;justify-content:center;color:#fff;font-size:24px;box-shadow:0 10px 24px rgba(22,119,255,.25)}
h1{margin:0;font-size:24px}.sub{color:var(--muted);margin-top:4px;font-size:13px}.field{margin:14px 0}.field label{display:block;font-size:13px;color:var(--muted);margin-bottom:7px}input{width:100%;height:44px;border:1px solid var(--line);border-radius:12px;padding:0 12px;font-size:16px;outline:none;background:#fff}input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(22,119,255,.12)}
.pw-wrap{position:relative}.toggle{position:absolute;right:8px;top:8px;border:0;background:#eef6ff;color:var(--primary);border-radius:9px;padding:6px 9px;cursor:pointer}.btn{width:100%;height:46px;border:0;border-radius:13px;background:var(--primary);color:#fff;font-weight:700;font-size:16px;margin-top:12px;cursor:pointer}.btn:hover{background:var(--primary2)}.err{color:#b00020;background:#fff0f0;border:1px solid #ffd0d0;border-radius:10px;padding:10px;margin:12px 0;display:none}.hint{font-size:12px;color:var(--muted);margin-top:12px;text-align:center}
</style></head><body>
<form class="login" method="POST" action="/hospital-login">
  <div class="logo"><div class="logo-icon">🏥</div><div><h1>医院账号运营发布台账</h1><div class="sub">两家医院账号发布记录与月度统计</div></div></div>
  <div id="err" class="err">用户名或密码错误</div>
  <div class="field"><label>用户名</label><input name="username" type="text" autocomplete="username" required autofocus></div>
  <div class="field"><label>密码</label><div class="pw-wrap"><input id="pw" name="password" type="text" autocomplete="current-password" required><button class="toggle" type="button" onclick="togglePw()">隐藏</button></div></div>
  <button class="btn" type="submit">登录发布台账</button>
  <div class="hint">与婚礼CRM、视频部HRPM账号独立</div>
</form>
<script>
if(new URLSearchParams(location.search).get('e'))document.getElementById('err').style.display='block';
function togglePw(){let p=document.getElementById('pw'),b=document.querySelector('.toggle');p.type=p.type==='password'?'text':'password';b.innerText=p.type==='password'?'显示':'隐藏'}
</script>
</body></html>"""

    def _require_hospital_auth(self, api=False):
        if api:
            self._send_json({"error": "医院账号运营发布台账需要登录"}, 401)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(self.HOSPITAL_LOGIN_PAGE_HTML.encode("utf-8"))

    VIDEO_LOGIN_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>HRPM·视频部 · 登录</title>
<style>
:root{--primary:#C4444A;--bg:#f6f2ee;--text:#2b2523;--muted:#8a7b76;--border:#eadfdb}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#fbf7f3,#f1e8e3);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:var(--text)}
.login{width:min(430px,92vw);background:rgba(255,255,255,.92);border:1px solid var(--border);border-radius:22px;box-shadow:0 20px 60px rgba(80,42,34,.12);padding:34px}
.logo{display:flex;align-items:center;gap:12px;margin-bottom:20px}.logo-icon{width:46px;height:46px;border-radius:16px;background:linear-gradient(135deg,var(--primary),#8f2930);display:flex;align-items:center;justify-content:center;color:#fff;font-size:24px;box-shadow:0 10px 24px rgba(196,68,74,.28)}
h1{margin:0;font-size:24px}.sub{color:var(--muted);margin-top:4px;font-size:13px}.field{margin:14px 0}.field label{display:block;font-size:13px;color:var(--muted);margin-bottom:7px}input{width:100%;height:44px;border:1px solid var(--border);border-radius:12px;padding:0 12px;font-size:16px;outline:none;background:#fff}input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(196,68,74,.12)}
.pw-wrap{position:relative}.toggle{position:absolute;right:8px;top:8px;border:0;background:#f7efeb;color:var(--primary);border-radius:9px;padding:6px 9px;cursor:pointer}
.btn{width:100%;height:46px;border:0;border-radius:13px;background:var(--primary);color:#fff;font-weight:700;font-size:16px;margin-top:12px;cursor:pointer}.err{color:#b00020;background:#fff0f0;border:1px solid #ffd0d0;border-radius:10px;padding:10px;margin:12px 0;display:none}.hint{font-size:12px;color:var(--muted);margin-top:12px;text-align:center}
</style></head><body>
<form class="login" method="POST" action="/video-login">
  <div class="logo"><div class="logo-icon">🎬</div><div><h1>HRPM·视频部</h1><div class="sub">项目人员一体化管理平台</div></div></div>
  <div id="err" class="err">用户名或密码错误</div>
  <div class="field"><label>用户名</label><input name="username" type="text" autocomplete="username" required autofocus></div>
  <div class="field"><label>密码</label><div class="pw-wrap"><input id="pw" name="password" type="text" autocomplete="current-password" required><button class="toggle" type="button" onclick="togglePw()">隐藏</button></div></div>
  <button class="btn" type="submit">登录HRPM·视频部</button>
  <div class="hint">三平台统一账号登录</div>
</form>
<script>
if(new URLSearchParams(location.search).get('e'))document.getElementById('err').style.display='block';
function togglePw(){let p=document.getElementById('pw'),b=document.querySelector('.toggle');p.type=p.type==='password'?'text':'password';b.innerText=p.type==='password'?'显示':'隐藏'}
</script>
</body></html>"""

    def _require_video_auth(self, api=False):
        if api:
            self._send_json({"error": "视频部HRPM需要登录"}, 401)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(self.VIDEO_LOGIN_PAGE_HTML.encode("utf-8"))

    EOS_LOGIN_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>恩万传媒 · 一体化运营平台 EOS · 登录</title>
<style>
:root{--primary:#1d67d8;--primary2:#155bbb;--bg:#f5f7fb;--text:#172033;--muted:#667085;--line:#dbe3ee}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#eaf3ff,#f7fbff);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:var(--text)}
.login{width:min(430px,92vw);background:rgba(255,255,255,.94);border:1px solid var(--line);border-radius:22px;box-shadow:0 20px 60px rgba(16,24,40,.12);padding:34px}
.logo{display:flex;align-items:center;gap:12px;margin-bottom:20px}.logo-icon{width:48px;height:48px;border-radius:16px;background:linear-gradient(135deg,var(--primary),#22a6f2);display:flex;align-items:center;justify-content:center;color:#fff;font-size:22px;font-weight:800;box-shadow:0 10px 24px rgba(29,103,216,.25)}
h1{margin:0;font-size:22px}.sub{color:var(--muted);margin-top:4px;font-size:13px}.field{margin:14px 0}.field label{display:block;font-size:13px;color:var(--muted);margin-bottom:7px}input{width:100%;height:44px;border:1px solid var(--line);border-radius:12px;padding:0 12px;font-size:16px;outline:none;background:#fff}input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(29,103,216,.12)}
.pw-wrap{position:relative}.toggle{position:absolute;right:8px;top:8px;border:0;background:#eef6ff;color:var(--primary);border-radius:9px;padding:6px 9px;cursor:pointer}.btn{width:100%;height:46px;border:0;border-radius:13px;background:var(--primary);color:#fff;font-weight:700;font-size:16px;margin-top:12px;cursor:pointer}.btn:hover{background:var(--primary2)}.err{color:#b00020;background:#fff0f0;border:1px solid #ffd0d0;border-radius:10px;padding:10px;margin:12px 0;display:none}.hint{font-size:12px;color:var(--muted);margin-top:12px;text-align:center}
</style></head><body>
<form class="login" method="POST" action="/eos-login">
  <div class="logo"><div class="logo-icon">E</div><div><h1>恩万传媒一体化运营平台</h1><div class="sub">EOS · 全公司运营底座</div></div></div>
  <div id="err" class="err">用户名或密码错误</div>
  <div class="field"><label>用户名</label><input name="username" type="text" autocomplete="username" required autofocus></div>
  <div class="field"><label>密码</label><div class="pw-wrap"><input id="pw" name="password" type="text" autocomplete="current-password" required><button class="toggle" type="button" onclick="togglePw()">隐藏</button></div></div>
  <button class="btn" type="submit">登录 EOS</button>
  <div class="hint">三平台统一账号登录</div>
</form>
<script>
if(new URLSearchParams(location.search).get('e'))document.getElementById('err').style.display='block';
function togglePw(){let p=document.getElementById('pw'),b=document.querySelector('.toggle');p.type=p.type==='password'?'text':'password';b.innerText=p.type==='password'?'显示':'隐藏'}
</script>
</body></html>"""

    def _require_eos_auth(self, api=False):
        if api:
            self._send_json({"error": "恩万传媒一体化运营平台(EOS)需要登录"}, 401)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(self.EOS_LOGIN_PAGE_HTML.encode("utf-8"))

    LOGIN_PAGE_HTML = """<!DOCTYPE html><html lang="zh-CN"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="/static/favicon-32.png">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="manifest" href="/static/manifest.json">
<meta name="apple-mobile-web-app-title" content="恩万工作台">
<meta name="theme-color" content="#FFFFFF">
<title>恩万工作台 · 登录</title>
<style>
*,*::before,*::after{margin:0;padding:0;box-sizing:border-box}
:root{--primary:#C4444A;--primary-dark:#A83338;--primary-light:#fef0ef;--text:#1a1a2e;--text-soft:#6b6b80}
body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;background:#F5F2EE;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px;color:var(--text);overflow:hidden}
.bg{position:fixed;inset:0;z-index:0}
.bg::before{content:'';position:absolute;top:-40%;right:-10%;width:600px;height:600px;background:radial-gradient(circle,rgba(196,68,74,.12) 0%,transparent 70%);border-radius:50%}
.bg::after{content:'';position:absolute;bottom:-30%;left:-10%;width:500px;height:500px;background:radial-gradient(circle,rgba(168,51,56,.08) 0%,transparent 70%);border-radius:50%}
.bg-dots{position:fixed;inset:0;z-index:0;background-image:radial-gradient(rgba(196,68,74,.07) 1px,transparent 1px);background-size:28px 28px;pointer-events:none}
.hero{position:relative;z-index:1;text-align:center;margin-bottom:40px;animation:heroIn .7s ease-out}
@keyframes heroIn{0%{opacity:0;transform:translateY(-15px)}100%{opacity:1;transform:translateY(0)}}
.hero .logo-img{width:210px;height:auto;display:block;margin:0 auto 18px;filter:drop-shadow(0 3px 14px rgba(0,0,0,0.40))}
.hero h1{font-size:26px;font-weight:800;color:var(--primary);letter-spacing:2px;margin-bottom:4px}
.hero p{font-size:13px;color:var(--text-soft);font-weight:300;letter-spacing:3px}
.login-wrapper{position:relative;z-index:1;width:100%;max-width:380px}
.card{background:rgba(255,255,255,.92);backdrop-filter:blur(12px);border-radius:16px;padding:36px 28px 32px;box-shadow:0 15px 50px rgba(0,0,0,.06),0 2px 8px rgba(0,0,0,.03);border:1px solid rgba(255,255,255,.7);animation:cardIn .5s ease-out .1s both}
@keyframes cardIn{0%{opacity:0;transform:translateY(12px) scale(.97)}100%{opacity:1;transform:translateY(0) scale(1)}}
.form-group{margin-bottom:20px}
label{display:block;font-size:11px;font-weight:500;color:var(--text);margin-bottom:5px;letter-spacing:.5px}
.input-wrap{position:relative}
.input-wrap input{width:100%;padding:10px 14px;border:1.5px solid #e8e4e0;border-radius:10px;font-size:14px;font-family:inherit;background:#fff;color:var(--text);outline:none;transition:all .2s}
.input-wrap input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(196,68,74,.1);background:#fff}
.input-wrap input::placeholder{color:#c0b8b0;font-weight:300}
.toggle-pw{position:absolute;right:10px;top:50%;transform:translateY(-50%);background:none;border:none;color:#b0a8a0;cursor:pointer;font-size:11px;padding:4px 8px;border-radius:6px;font-family:inherit;transition:all .15s}
.toggle-pw:hover{color:var(--primary);background:var(--primary-light)}
.btn{position:relative;width:100%;padding:12px;background:linear-gradient(135deg,#C4444A,#A83338);color:#fff;border:none;border-radius:10px;font-size:14px;font-weight:600;cursor:pointer;transition:all .3s;letter-spacing:4px;font-family:inherit;overflow:hidden}
.btn::before{content:'';position:absolute;inset:0;background:linear-gradient(135deg,rgba(255,255,255,.12),transparent 50%);opacity:0;transition:opacity .3s}
.btn:hover{box-shadow:0 8px 25px rgba(196,68,74,.35);transform:translateY(-2px)}
.btn:hover::before{opacity:1}
.btn:active{transform:translateY(0);box-shadow:0 3px 10px rgba(196,68,74,.2)}
.btn:disabled{opacity:.5;cursor:not-allowed;transform:none}
.error{background:rgba(196,68,74,.06);border:1px solid rgba(196,68,74,.12);color:var(--primary);padding:10px 14px;border-radius:10px;font-size:12px;margin-bottom:20px;text-align:center;display:none}
.footer{text-align:center;margin-top:24px;font-size:10px;color:#c8c0b8;letter-spacing:1px;font-weight:300}
</style></head><body>
<div class="bg"></div><div class="bg-dots"></div>
<div class="login-wrapper">
<div class="hero">
  <img class="logo-img" src="/static/logo.png" alt="恩万传媒">
  <h1>恩万工作台</h1>
  <p>恩万管理系统 · 统一入口</p>
</div>
<div class="card">
<div id="err" class="error"></div>
<form method="POST" action="/login" id="loginForm">
<div class="form-group">
<label>姓名</label>
<div class="input-wrap">
<input type="text" name="username" placeholder="请输入中文姓名" autofocus>
</div>
</div>
<div class="form-group">
<label>密码</label>
<div class="input-wrap">
<input type="password" name="password" id="pw" placeholder="输入密码" autocomplete="current-password">
<button type="button" class="toggle-pw" onclick="togglePw()">显示</button>
</div>
</div>
<button type="submit" class="btn" id="loginBtn">登 录</button>
</form>
</div>
<div class="footer">恩万文化传媒 · 一体化运营平台</div>
</div>
<script>
(function(){function g(n){var m=document.cookie.match(new RegExp('(?:^|; )'+n+'=([^;]*)'));return m?m[1]:null}var K='enwan_session',t=g('session');if(t){try{localStorage.setItem(K,t)}catch(e){}}else{var s=null;try{s=localStorage.getItem(K)}catch(e){}if(s){document.cookie='session='+s+'; Path=/; Max-Age=15552000; SameSite=Lax';location.reload()}}})()
function togglePw(){var p=document.getElementById('pw');var b=event.target;if(p.type==='password'){p.type='text';b.textContent='隐藏'}else{p.type='password';b.textContent='显示'}}
var params=new URLSearchParams(window.location.search);if(params.get('e')){var e=document.getElementById('err');e.style.display='block';e.textContent=decodeURIComponent(params.get('e'))}
document.getElementById('loginForm').addEventListener('submit',function(){var btn=document.getElementById('loginBtn');btn.disabled=true;btn.innerHTML='登录中…'})
</script>
</body></html>"""

    def _require_auth(self):
        """返回登录页面"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(self.LOGIN_PAGE_HTML.encode("utf-8"))

    def _publish_key(self, key):
        key = (key or "renmin").strip().lower()
        return key if key in PUBLISH_CONFIGS else "renmin"

    def _publish_file(self, key):
        return PUBLISH_DATA_FILES[self._publish_key(key)]

    def _load_publish_tracker(self, key="renmin"):
        os.makedirs(PUBLISH_DIR, exist_ok=True)
        key = self._publish_key(key)
        cfg = PUBLISH_CONFIGS[key]
        data_file = self._publish_file(key)
        if not os.path.exists(data_file):
            return {
                "hospital_key": key,
                "project": cfg["project"],
                "title": cfg["title"],
                "year": date.today().year,
                "month": date.today().month,
                "accounts": cfg["accounts"],
                "records": []
            }
        with open(data_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("hospital_key", key)
        data.setdefault("project", cfg["project"])
        data.setdefault("title", cfg["title"])
        data.setdefault("year", date.today().year)
        data.setdefault("month", date.today().month)
        data.setdefault("accounts", cfg["accounts"])
        data.setdefault("records", [])
        return data

    def _save_publish_tracker(self, data, key="renmin"):
        os.makedirs(PUBLISH_DIR, exist_ok=True)
        key = self._publish_key(key)
        cfg = PUBLISH_CONFIGS[key]
        data_file = self._publish_file(key)
        if os.path.exists(data_file):
            import shutil
            bak_dir = os.path.join(PUBLISH_DIR, "backups")
            os.makedirs(bak_dir, exist_ok=True)
            shutil.copy2(data_file, os.path.join(bak_dir, f"hospital_publish_{key}_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json.bak"))
        clean = {
            "hospital_key": key,
            "project": cfg["project"],
            "title": cfg["title"],
            "year": int(data.get("year") or date.today().year),
            "month": int(data.get("month") or date.today().month),
            "accounts": [str(x).strip() for x in data.get("accounts", cfg["accounts"]) if str(x).strip()][:6],
            "records": []
        }
        while len(clean["accounts"]) < 6:
            clean["accounts"].append(cfg["accounts"][len(clean["accounts"])])
        for r in data.get("records", []):
            clean["records"].append({
                "id": str(r.get("id") or secrets.token_hex(6)),
                "date": str(r.get("date", ""))[:10],
                "account": str(r.get("account", "")),
                "title": str(r.get("title", "")),
                "status": str(r.get("status", "已发布")),
                "platform": str(r.get("platform", "抖音")),
                "video_type": str(r.get("video_type", "")),
                "link": str(r.get("link", "")),
                "note": str(r.get("note", "")),
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            })
        tmp = data_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, data_file)
        return clean

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, data, filename, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        from urllib.parse import quote
        self.send_header("Content-Disposition", f'attachment; filename="{quote(filename)}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length == 0: return {}
        raw = self.rfile.read(length)
        ct = self.headers.get("Content-Type", "")
        if "application/json" in ct: return json.loads(raw)
        parts = raw.decode("utf-8").split("&")
        result = {}
        for p in parts:
            if "=" in p:
                k, v = p.split("=", 1)
                from urllib.parse import unquote_plus
                result[unquote_plus(k)] = unquote_plus(v)
        return result

    def _read_video_excel_upload(self):
        """Read one bounded multipart XLSX upload without the removed cgi module."""
        from email import policy
        from email.parser import BytesParser
        ct = self.headers.get("Content-Type", "")
        if not ct.lower().startswith("multipart/form-data") or "\r" in ct or "\n" in ct:
            raise ValueError("请求必须为 multipart/form-data")
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            raise ValueError("无效的上传长度")
        if length <= 0:
            raise ValueError("未收到Excel文件")
        if length > 32 * 1024 * 1024:
            raise OverflowError("Excel上传请求不能超过32MB")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("上传数据不完整")
        msg = BytesParser(policy=policy.default).parsebytes(("Content-Type: " + ct + "\r\nMIME-Version: 1.0\r\n\r\n").encode("utf-8") + raw)
        if not msg.is_multipart() or msg.defects:
            raise ValueError("上传格式错误")
        parts = [part for part in msg.iter_parts() if part.get_param("name", header="content-disposition") == "file" and part.get_filename()]
        if len(parts) != 1:
            raise ValueError("请选择一个Excel文件")
        part = parts[0]
        name = part.get_filename().replace("\\", "/").split("/")[-1]
        content = part.get_payload(decode=True)
        if not name.lower().endswith(".xlsx") or not content:
            raise ValueError("只支持非空 .xlsx 文件")
        return name, content

    def _read_multipart(self):
        """解析 multipart/form-data → (fields, files)。files=[{name, filename, content_type, data}]"""
        length = int(self.headers.get("Content-Length", 0))
        ct = self.headers.get("Content-Type", "")
        if length == 0 or "multipart/form-data" not in ct:
            return {}, []
        raw = self.rfile.read(length)
        boundary = None
        for part in ct.split(";"):
            part = part.strip()
            if part.startswith("boundary="):
                boundary = part[len("boundary="):].strip().strip('"')
        if not boundary:
            return {}, []
        delim = ("--" + boundary).encode()
        fields, files = {}, []
        for chunk in raw.split(delim):
            chunk = chunk.strip(b"\r\n")
            if not chunk or chunk == b"--":
                continue
            if b"\r\n\r\n" in chunk:
                head, body = chunk.split(b"\r\n\r\n", 1)
            elif b"\n\n" in chunk:
                head, body = chunk.split(b"\n\n", 1)
            else:
                continue
            body = body.rstrip(b"\r\n")
            name, filename, content_type = None, None, "application/octet-stream"
            for line in head.decode("utf-8", "ignore").split("\r\n"):
                low = line.strip()
                if low.lower().startswith("content-disposition"):
                    for p in low.split(";"):
                        p = p.strip()
                        if p.lower().startswith("name="):
                            name = p.split("=", 1)[1].strip().strip('"')
                        elif p.lower().startswith("filename="):
                            filename = p.split("=", 1)[1].strip().strip('"')
                elif low.lower().startswith("content-type:"):
                    content_type = low.split(":", 1)[1].strip()
            if filename is not None:
                files.append({"name": name, "filename": filename, "content_type": content_type, "data": body})
            elif name is not None:
                fields[name] = body.decode("utf-8", "ignore")
        return fields, files

    def _enrich_data(self, data):
        """Inject computed fields"""
        # Auto-fix crew mapping for existing clients based on wedding_type
        CREW_MAP = {"总监档": ["photographer_1","photographer_2","photographer_3","quick_editor"],
                     "双机位": ["photographer_1","photographer_2"],
                     "单机位": ["photographer_1"],
                     "双机位+快剪": ["photographer_1","photographer_2","quick_editor"]}
        ALL_ROLES = ["photographer_1","photographer_2","photographer_3","quick_editor"]
        for c in data["clients"]:
            wt = c.get("wedding_type", "")
            needed = CREW_MAP.get(wt)
            if needed:
                for p in c.get("projects", []):
                    fix_needed = False
                    for f in ALL_ROLES:
                        cur = p.get(f, "")
                        if not cur or cur == "" or cur == "待安排":
                            fix_needed = True
                            break
                    if fix_needed:
                        for f in ALL_ROLES:
                            cur = p.get(f, "")
                            if not cur or cur == "" or cur == "待安排":
                                p[f] = "待定" if f in needed else "无"
        # Strip profile fields before persisting (they live in client_profiles.json)
        import copy
        strip_data = copy.deepcopy(data)
        strip_data["staff_list"] = []
        for c in strip_data.get("clients", []):
            for k in list(PROFILE_FIELDS):
                if k in c:
                    del c[k]
        try:
            with open(DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(strip_data, f, ensure_ascii=False, indent=2)
        except: pass
        data["_funnel"] = compute_funnel(data)
        data["_forecast"] = compute_forecast(data)
        data["_suggestions"] = compute_suggestions(data)
        data["_festival_list"] = compute_festival_list(data)
        data["_birthday_today"] = [c["name"] for c in compute_birthday_clients(data)]
        data["_a_warnings"] = compute_overdue_a_warning(data)
        for c in data["clients"]:
            c["_activity"] = get_activity_score(c)
            tier = c.get("tier", "B")
            best_stage = "初次接触"
            for p in c.get("projects", []):
                s = p.get("stage", "初次接触")
                if s in data["stages"] and data["stages"].index(s) < data["stages"].index(best_stage):
                    best_stage = s
            c["_suggested_revisit"] = c.get("next_revisit_date", "") or suggested_revisit_date(best_stage, c.get("last_contact_date", ""))
            # Next contact date - for 初次接触/考虑中: day1 then day3; for 已付款: wedding node dates
            nc_date = ""
            if best_stage in ("初次接触", "考虑中"):
                # First contact day1 = last_contact or today; default 3-day revisit
                base_d = date.today()
                lc = c.get("last_contact_date", "")
                if lc:
                    try: base_d = max(base_d, date.fromisoformat(lc.split("T")[0]))
                    except: pass
                nc_date = (base_d + timedelta(days=3)).isoformat()
            elif best_stage == "已付款":
                wd = c.get("wedding_date", "")
                if wd:
                    try:
                        wdd = date.fromisoformat(wd)
                        # Get the earliest upcoming node
                        nodes = [30, 15, 7, 3]
                        for n in nodes:
                            nd = wdd - timedelta(days=n)
                            if nd >= date.today():
                                nc_date = nd.isoformat()
                                break
                    except: pass
            c["_next_contact_date"] = nc_date
            # Wedding countdown
            wc = compute_wedding_countdown(c.get("wedding_date", ""))
            c["_wedding_countdown"] = wc
            # Auto reminders
            c["_auto_reminders"] = compute_auto_reminders(c.get("wedding_date", ""))
            # Overdue reminders (wedding nodes past due + unchecked, birthday today + unchecked)
            overdue_list = []
            done = c.get("reminders_done", [])
            for r in c["_auto_reminders"]:
                if r.get("is_overdue"):
                    key = f"wedding_{r['days_before']}"
                    if key not in done:
                        overdue_list.append({
                            "type": "wedding",
                            "label": r["name"],
                            "days_before": r["days_before"],
                            "target_date": r["date"],
                            "key": key,
                        })
            bd = c.get("birthday", "")
            bd2 = c.get("birthday_2", "")
            _today_md = date.today().strftime("%m-%d")
            bd_match = (bd[-5:] if len(bd)>5 else bd) == _today_md if bd else False
            bd2_match = (bd2[-5:] if len(bd2)>5 else bd2) == _today_md if bd2 else False
            if bd_match or bd2_match:
                key = "birthday"
                if key not in done:
                    bdLabel = "🎂 " + ("生日①" if bd_match else "生日②")
                    overdue_list.append({
                        "type": "birthday",
                        "label": bdLabel,
                        "key": key,
                    })
            c["_overdue_reminders"] = overdue_list
            # Source ROI
            c["_has_contact_info"] = bool(c.get("phone", ""))
            # Staff aggregated location for each project
            for p in c.get("projects", []):
                if p.get("staff_schedule"):
                    p["_staff_location"] = aggregate_staff_locations(p)
        # Source ROI aggregation
        src_stats = {}
        for c in data["clients"]:
            src = c.get("source", "") or "未知"
            if src not in src_stats:
                src_stats[src] = {"total": 0, "signed": 0, "lost": 0}
            src_stats[src]["total"] += 1
            signed_any = any(p.get("stage") == "已付款" for p in c.get("projects", []))
            lost_any = any(p.get("stage") == "流失" for p in c.get("projects", []))
            if signed_any: src_stats[src]["signed"] += 1
            if lost_any: src_stats[src]["lost"] += 1
        data["_source_roi"] = [{"source": k, **v} for k, v in src_stats.items()]
        # Outsourcing ratio
        outsource_stats = {"total": 0, "outsource": 0, "company": 0}
        outsource_projects = 0
        company_projects = 0
        staff_map = {s["name"]: s for s in data.get("staff_list", [])}
        for c in data["clients"]:
            for p in c.get("projects", []):
                for f in ["photographer_1", "photographer_2", "photographer_3", "quick_editor"]:
                    name = p.get(f, "")
                    if name:
                        si = staff_map.get(name, {})
                        attr = si.get("attribute", "公司")
                        if attr == "外包":
                            outsource_projects += 1
                        else:
                            company_projects += 1
        for s in data.get("staff_list", []):
            outsource_stats["total"] += 1
            if s.get("attribute", "公司") == "外包":
                outsource_stats["outsource"] += 1
            else:
                outsource_stats["company"] += 1
        data["_outsource_ratio"] = {
            "staff": outsource_stats,
            "project_counts": {"outsource": outsource_projects, "company": company_projects}
        }
        # Outsourcing cost analysis (人次的费用)
        outsource_cost = 0
        company_cost = 0
        outsource_headcount = 0
        company_headcount = 0
        for c in data["clients"]:
            for p in c.get("projects", []):
                for f in ["photographer_1", "photographer_2", "photographer_3", "quick_editor"]:
                    name = p.get(f, "")
                    if name:
                        si = staff_map.get(name, {})
                        attr = si.get("attribute", "公司")
                        unit_price = int(si.get("unit_price", 0) or 0)
                        if attr == "外包":
                            outsource_headcount += 1
                            outsource_cost += unit_price
                        else:
                            company_headcount += 1
                            company_cost += unit_price
        data["_outsource_cost"] = {
            "total_headcount": outsource_headcount + company_headcount,
            "outsource_headcount": outsource_headcount,
            "company_headcount": company_headcount,
            "outsource_cost": outsource_cost,
            "company_cost": company_cost,
            "total_cost": outsource_cost + company_cost
        }
        # Monthly trend
        monthly = {}
        for c in data["clients"]:
            m = c.get("created_at", "")[:7]
            if m: monthly[m] = monthly.get(m, 0) + 1
        data["_monthly_trend"] = [{"month": k, "count": v} for k, v in sorted(monthly.items())]
        # Lost reason pie - from both project lost_reason and client churn_reasons
        lost_reasons = {}
        for c in data["clients"]:
            for p in c.get("projects", []):
                if p.get("stage") == "流失" and p.get("lost_reason"):
                    r = p["lost_reason"]
                    lost_reasons[r] = lost_reasons.get(r, 0) + 1
            # Also collect from client-level churn_reasons
            for r in c.get("churn_reasons", []):
                if r:
                    lost_reasons[r] = lost_reasons.get(r, 0) + 1
        total_clients = len(data["clients"])
        lost_clients = sum(1 for c in data["clients"] if any(p.get("stage")=="流失" for p in c.get("projects",[])))
        data["_lost_reasons"] = [{"reason": k, "count": v} for k, v in lost_reasons.items()]
        data["_lost_reasons_list"] = LOST_REASONS
        data["_lost_ratio"] = {"total": total_clients, "lost": lost_clients, "rate": round(lost_clients/total_clients*100,1) if total_clients else 0}
        return data

    def _proxy_qicai(self, path):
        import http.client
        _pfx = "/qicai2" if path.startswith("/qicai2") else "/qicai"
        target = path[len(_pfx):]
        if not target.startswith("/"):
            target = "/" + target
        if "?" in self.path:
            target += "?" + self.path.split("?", 1)[1]
        body = b""
        if self.command == "POST":
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(n) if n else b""
        try:
            conn = http.client.HTTPConnection("127.0.0.1", 9004, timeout=30)
            fwd = {}
            for k, v in self.headers.items():
                lk = k.lower()
                if lk in ("host", "content-length", "connection"):
                    continue
                fwd[k] = v
            conn.request(self.command, target, body=body, headers=fwd)
            resp = conn.getresponse()
            data = resp.read()
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                lk = k.lower()
                if lk in ("transfer-encoding", "connection", "content-length"):
                    continue
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            conn.close()
        except Exception as e:
            self._send_json({"error": "器材系统代理失败: " + str(e)}, 502)

    # ─── 采一 / 采四 任务发布平台（复用石化平台表单与 HRPM 同步逻辑，仅白名单 4 人可用）───
    def _tp_guard(self):
        info = self._session_info()
        if not info:
            self._send_json({"error": "需要登录"}, 401)
            return None
        if not _tp_can_access(info.get("name", "")):
            self._send_json({"error": "无该平台访问权限"}, 403)
            return None
        return info

    def _tp_get(self, path, pf):
        info = self._tp_guard()
        if not info:
            return
        if path == pf["page"]:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            with open(pf["index_file"], "rb") as f:
                content = f.read()
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        suffix = path[len(pf["api"]):]
        if suffix == "list":
            data = _tp_load(pf)
            tasks = data.get("tasks", [])
            for t in tasks:
                if t.get("status") == "待接单":
                    _petro_decorate(t)
            self._send_json({"tasks": tasks, "role": "admin", "label": pf["label"],
                             "me": info.get("name", "")})
            return
        if suffix == "pending":
            data = _tp_load(pf)
            pending = [t for t in data.get("tasks", []) if t.get("status") == "待接单"]
            for t in pending:
                _petro_decorate(t)
            self._send_json({"pending": pending, "total": len(pending)})
            return
        if suffix.startswith("file/"):
            from urllib.parse import unquote
            disk_name = unquote(suffix[len("file/"):])
            if ".." in disk_name or "/" in disk_name or "\\" in disk_name:
                self._send_json({"error": "非法路径"}, 400)
                return
            fp = os.path.join(pf["upload_dir"], disk_name)
            if not os.path.exists(fp):
                self._send_json({"error": "文件不存在"}, 404)
                return
            with open(fp, "rb") as f:
                content = f.read()
            import mimetypes
            mt = mimetypes.guess_type(disk_name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", mt)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        self._send_json({"error": "接口不存在"}, 404)

    def _tp_post(self, path, pf):
        info = self._tp_guard()
        if not info:
            return
        suffix = path[len(pf["api"]):]
        if suffix == "upload":
            fields, files = self._read_multipart()
            if not files:
                self._send_json({"error": "未收到文件"}, 400)
                return
            os.makedirs(pf["upload_dir"], exist_ok=True)
            import re as _re
            saved = []
            for f in files:
                fn = str(f.get("filename") or "file")
                safe_fn = _re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', fn)
                disk_name = secrets.token_hex(8) + "_" + safe_fn
                with open(os.path.join(pf["upload_dir"], disk_name), "wb") as fp:
                    fp.write(f.get("data") or b"")
                saved.append({"name": fn, "path": disk_name, "size": len(f.get("data") or b"")})
            self._send_json({"success": True, "files": saved})
            return
        try:
            body = self._read_body()
        except Exception as e:
            self._send_json({"error": "Invalid body: %s" % e}, 400)
            return
        data = _tp_load(pf)
        tasks = data.get("tasks", [])
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        key = int(body.get("key", 0) or 0)
        task = None
        if suffix in ("edit", "assign", "resync", "status"):
            task = next((t for t in tasks if t.get("_key") == key), None)
            if not task:
                self._send_json({"error": "任务不存在"}, 404)
                return

        if suffix == "publish":
            f = _tp_body_fields(body)
            err = _tp_validate(f)
            if err:
                self._send_json({"error": err}, 400)
                return
            maxkey = max([t.get("_key", 0) for t in tasks], default=0)
            new = {"_key": maxkey + 1, "created_at": now_ts, "updated_at": now_ts,
                   "client": info.get("name", ""), "status": "待接单", "notified": False,
                   "notified_group": False, "assignments": []}
            _tp_apply(new, f, pf, is_new=True)
            tasks.insert(0, new)
            data["tasks"] = tasks
            data["seq"] = int(data.get("seq", 1)) + 1
            _tp_save(pf, data)
            self._send_json({"success": True, "task": new})
            return

        if suffix == "edit":
            if task.get("status") in ("已完成", "已取消"):
                self._send_json({"error": "该状态的任务不可修改"}, 400)
                return
            f = _tp_body_fields(body)
            err = _tp_validate(f)
            if err:
                self._send_json({"error": err}, 400)
                return
            _tp_apply(task, f, pf)
            task["updated_at"] = now_ts
            task["updated_by"] = info.get("name", "")
            task["edited"] = True
            task["notified"] = False
            task["notified_group"] = False
            if task.get("status") == "已安排":
                task["pending_resync"] = True
            _tp_save(pf, data)
            self._send_json({"success": True, "task": task})
            return

        if suffix == "assign":
            if task.get("status") == "已安排" and task.get("hrpm_refs") and not task.get("pending_resync"):
                self._send_json({"success": True, "task": task, "written": task["hrpm_refs"]}); return
            if task.get("status") != "待接单" or task.get("hrpm_refs"):
                self._send_json({"error": "任务已接单或状态不允许，请使用同步操作"}, 409); return
            written = _tp_write_hrpm(task, pf)
            task["assignments"] = written
            task["hrpm_refs"] = written
            task["status"] = "已安排"
            task["pending_resync"] = False
            task["updated_at"] = now_ts
            _tp_save(pf, data)
            self._send_json({"success": True, "task": task, "written": written})
            return

        if suffix == "resync":
            _petro_clear_hrpm_refs(task.get("hrpm_refs") or [], pf)
            written = _tp_write_hrpm(task, pf)
            task["hrpm_refs"] = written
            task["assignments"] = written
            task["pending_resync"] = False
            task["updated_at"] = now_ts
            _tp_save(pf, data)
            self._send_json({"success": True, "task": task, "written": written})
            return

        if suffix == "status":
            st = str(body.get("status", "")).strip()
            if st not in PETRO_STATUS:
                self._send_json({"error": "状态无效"}, 400)
                return
            task["status"] = st
            task["updated_at"] = now_ts
            _tp_save(pf, data)
            self._send_json({"success": True, "task": task})
            return

        self._send_json({"error": "接口不存在"}, 404)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/video-schedule/agent-workbench":
            # Separate, read-only service identity; never accept an employee or admin password.
            token = os.environ.get("HRPM_AGENT_READ_TOKEN", "")
            supplied = self.headers.get("Authorization", "")
            if len(token) < 32:
                self._send_json({"error": "Agent read interface disabled"}, 503); return
            if not secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
                self._send_json({"error": "Unauthorized"}, 401); return
            with _VIDEO_WRITE_LOCK:
                data = load_video_data_file()
                if hrpm_tasks.needs_initialization(data):
                    self._send_json({"error": "Task IDs not initialized; open the admin workbench first"}, 409); return
                today = _video_today()
                tasks = hrpm_tasks.workbench_tasks(data, None, today)
                # Free-text exception notes remain in the authenticated human workbench.
                for task in tasks:
                    task.pop("issue_note", None)
                # Only aggregate integrity counts cross the existing read-only Agent boundary.
                audit_counts = _video_integrity_audit(data)["counts"]
                critical_codes = ("duplicate_project_row", "duplicate_project_uid",
                    "legacy_locked_cost", "unknown_or_ambiguous_project", "missing_or_duplicate_link",
                    "link_mismatch", "duplicate_auto_cost", "orphan_or_mismatched_cost")
                critical = sum(audit_counts.get(code, 0) for code in critical_codes)
                self._send_json({"schema_version": 1, "today": today, "tasks": tasks,
                    "summary": hrpm_tasks.summarize_tasks(tasks, today),
                    "execution": hrpm_tasks.execution_summary(tasks),
                    "integrity": {"critical": critical, "review": sum(audit_counts.values()) - critical - audit_counts.get("unassigned_project", 0)}})
            return
        if path.startswith("/qicai"):
            self._proxy_qicai(path)
            return
        # 静态资源（logo 等，无需登录）
        if path.startswith("/static/"):
            self._send_static_file(path)
            return
        # 退出登录
        if path == "/logout":
            cookie = self.headers.get("Cookie", "")
            for c in cookie.split(";"):
                c = c.strip()
                if c.startswith("session="):
                    sessions.pop(c[8:], None)
            self.send_response(302)
            self.send_header("Set-Cookie", "session=; Path=/; Max-Age=0")
            self.send_header("Location", "/")
            self.end_headers()
            return
        # 改密页（需已登录；仅员工34/员工12/员工20可进，员工不能自助改密→重定向主页）
        if path == "/change-password":
            _info = self._session_info()
            if not _info:
                self._require_auth()
                return
            if _info.get("name") not in ("员工34", "员工12", "员工20"):
                self.send_response(302)
                self.send_header("Location", "/")
                self.end_headers()
                return
            self._send_change_pw_page()
            return
        # 员工档案数据接口（花名册+生日密码；密码仅管理员可见）
        if path == "/api/staff-profiles":
            info = self._session_info()
            if not info:
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                _sp = json.load(open(os.path.join(CRM_DIR, "staff_profiles.json"), encoding="utf-8"))
            except Exception:
                self._send_json({"error": "数据未初始化"}, 500)
                return
            _me = info.get("name")
            _is_mgr = _me in ("员工34", "员工12", "员工20")
            # 管理员可选是否显示离职人员（?show_left=1）
            _show_left = False
            if _is_mgr:
                try:
                    _qs = parse_qs(urlparse(self.path).query)
                    _show_left = _qs.get("show_left", ["0"])[0] == "1"
                except Exception:
                    pass
            _emps = []
            for _e in _sp.get("employees", []):
                # 离职人员默认不进通讯录；管理员传 show_left=1 时才返回
                if _e.get("status") == "离职" and not _show_left:
                    continue
                _e2 = dict(_e)
                _can = _is_mgr or (_e2.get("name") == _me)
                _e2["can_view_pw"] = _can
                if not _can:
                    _e2["password"] = ""
                _emps.append(_e2)
            self._send_json({"show_pw": _is_mgr, "me": _me, "is_mgr": _is_mgr,
                             "show_left": _show_left, "employees": _emps})
            return
        # 用户管理页（仅员工34+员工12）
        if path == "/users":
            if not self._session_info():
                self._require_auth()
                return
            if not self._is_user_manager():
                self._send_json({"error": "用户管理仅员工34/员工12可访问"}, 403)
                return
            self._send_users_page()
            return
        # 用户列表接口（仅员工34+员工12）
        if path == "/api/users/list":
            if not self._is_user_manager():
                self._send_json({"error": "用户管理仅员工34/员工12可访问"}, 403)
                return
            u = _load_users()
            modmap = {m[0]: m[1] for m in self.MODULES if m[0] != "cheka"}
            users = []
            for k, v in u["users"].items():
                perms = v.get("permissions", {})
                visible = [modmap[m] for m, pv in perms.items() if pv == "rw"]
                readonly = [modmap[m] for m, pv in perms.items() if pv == "r"]
                users.append({"name": k, "role": v.get("role", "viewer"),
                              "enabled": v.get("enabled", True),
                              "must_change": v.get("must_change", False),
                              "department": v.get("department", ""),
                              "visible": visible, "readonly": readonly})
            self._send_json({"users": users})
            return
        # 用户权限查询（GET，仅员工34+员工12）
        if path == "/api/users/permissions":
            if not self._is_user_manager():
                self._send_json({"error": "用户管理仅员工34/员工12可访问"}, 403)
                return
            qs = parse_qs(urlparse(self.path).query)
            name = qs.get("name", [""])[0]
            u = _load_users()
            if name not in u["users"]:
                self._send_json({"error": "账号不存在"}, 404)
                return
            self._send_json({"name": name, "permissions": u["users"][name].get("permissions", {})})
            return
        # 契卡档案页（仅员工34+员工12）
        if path == "/cheka":
            if not self._session_info():
                self._require_auth()
                return
            if not self._can_cheka():
                self._send_json({"error": "无权限"}, 403)
                return
            self._cheka_page()
            return
        # 契卡档案数据接口（仅员工34+员工12）
        if path == "/cheka/data":
            if not self._can_cheka():
                self._send_json({"error": "无权限"}, 403)
                return
            qs = parse_qs(urlparse(self.path).query)
            d = qs.get("d", [""])[0]
            if d:
                try:
                    self._send_json(_cheka_decrypt(d))
                except Exception:
                    self._send_json({"error": "没有这个日期的存档"}, 404)
            else:
                self._send_json({"dates": _cheka_list()})
            return
        # 恩万传媒一体化运营平台(EOS) 使用独立登录
        if path == "/project-center" or path.startswith("/api/project-center/"):
            if not self._check_eos_auth():
                self._require_eos_auth(api=path.startswith("/api/"))
                return
        # 视频部 HRPM 使用独立登录；不复用婚礼CRM Cookie
        elif path == "/video-schedule" or path.startswith("/api/video-schedule/"):
            if not self._check_video_auth():
                self._require_video_auth(api=path.startswith("/api/"))
                return
            if not self._can_access_video():
                self._send_json({"error": "仅已关联排期的内部员工及管理员可访问HRPM"}, 403)
                return
        # 医院账号运营发布台账使用独立登录；不复用婚礼CRM/HRPM Cookie
        elif path == "/hospital-publish" or path == "/api/hospital-publish/data":
            if not self._check_hospital_auth():
                self._require_hospital_auth(api=path.startswith("/api/"))
                return
        # 采一 / 采四 任务发布平台：复用工作台账号，仅白名单 4 人可进
        elif _tp_of_path(path):
            if not self._check_auth():
                self._require_auth()
                return
            _tinfo = self._session_info() or {}
            if not _tp_can_access(_tinfo.get("name", "")):
                self._send_json({"error": "无该平台访问权限"}, 403)
                return
        # 全部页面(含/api/data、灯光库存)都需登录；婚礼CRM走原登录
        else:
            if not self._check_auth():
                self._require_auth()
                return
            info = self._session_info()
            if info and info.get("role") == "client":
                allowed = (path in ("/", "", "/petro", "/change-password", "/logout") or
                           path.startswith("/api/petro/") or path.startswith("/static/"))
                if not allowed:
                    self._send_json({"error": "甲方账号仅可访问石化任务发布模块"}, 403)
                    return
        try:
            parsed = urlparse(self.path)
            path = parsed.path

            _tpf = _tp_of_path(path)
            if _tpf:
                self._tp_get(path, _tpf)
                return

            if path == "/api/data":
                data = load_data()
                self._send_json(self._enrich_data(data))
            elif path in ("/", ""):
                self._send_portal()
            elif path == "/crm" or path == "/dashboard_live.html":
                self._send_html(DASHBOARD_FILE)
            elif path == "/video-schedule":
                page_file = VIDEO_DASHBOARD_FILE if self._is_admin() else VIDEO_STAFF_FILE
                if not os.path.isfile(page_file):
                    self._send_json({"error": "HRPM界面尚未安装，请联系管理员"}, 503); return
                with open(page_file, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/project-center":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(PROJECT_CENTER_FILE, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/api/project-center/data":
                self._send_json(_load_project_center())
                return
            elif path == "/venue":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(VENUE_FILE, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/api/venue/data":
                info = self._session_info() or {}
                data = _load_venues()
                self._send_json({"venues": data.get("venues", []),
                                 "role": info.get("role", ""), "name": info.get("name", "")})
                return
            elif path.startswith("/api/venue/file/"):
                from urllib.parse import unquote
                disk_name = unquote(path.rsplit("/", 1)[-1])
                if ".." in disk_name or "/" in disk_name or "\\" in disk_name:
                    self._send_json({"error": "非法路径"}, 400); return
                fp = os.path.join(VENUE_UPLOAD_DIR, disk_name)
                if not os.path.exists(fp):
                    self._send_json({"error": "文件不存在"}, 404); return
                with open(fp, "rb") as f:
                    content = f.read()
                import mimetypes
                mt = mimetypes.guess_type(disk_name)[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", mt)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            elif path == "/api/project-center/expenses":
                info = self._session_info()
                if not info:
                    self._send_json({"error": "需要登录"}, 401)
                    return
                me = info.get("name", "")
                role = info.get("role", "viewer")
                cfg = ef.load_config()
                data = ef.load_orders()
                orders = data.get("orders", [])
                visible = ef.visible_orders(orders, me, role, cfg)
                pc = _load_project_center()
                project_numbers = set()
                for p in pc.get("projects", []):
                    for fld in ("id", "pre"):
                        v = str(p.get(fld) or "").strip()
                        if v:
                            project_numbers.add(v)
                enriched = []
                for o in visible:
                    o = dict(o)
                    o["status_label"] = ef.STATUS_LABEL.get(o.get("status"), o.get("status", ""))
                    node = o.get("node")
                    o["node_label"] = ef.NODE_LABEL.get(node, "") if node else ""
                    o["node_approver"] = ef.node_approver(node, o, cfg) if node else ""
                    o["chain_ok"] = ef.verify_chain(o)
                    can_act = False
                    if node and o["node_approver"] and o["node_approver"] == me:
                        can_act = True
                    if o.get("status") == "supplement" and o.get("applicant") == me:
                        can_act = True
                    o["can_act"] = can_act
                    enriched.append(o)
                enriched.sort(key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""), reverse=True)
                approvers = ef.all_approvers(cfg)
                self._send_json({
                    "orders": enriched,
                    "me": {"name": me, "role": role},
                    "is_admin": role == "admin",
                    "is_approver": me in approvers,
                    "config": {
                        "project_types": cfg.get("project_types", []),
                        "cost_types": cfg.get("cost_types", []),
                        "public_project_no": cfg.get("public_project_no", ""),
                        "departments": cfg.get("departments", []),
                    },
                })
                return
            elif path.startswith("/api/project-center/expense-attachment"):
                info = self._session_info()
                if not info:
                    self._send_json({"error": "需要登录"}, 401)
                    return
                me = info.get("name", "")
                role = info.get("role", "viewer")
                fid = parse_qs(parsed.query).get("file", [""])[0]
                if not fid:
                    self._send_json({"error": "缺少附件ID"}, 400)
                    return
                data = ef.load_orders()
                cfg = ef.load_config()
                visible = ef.visible_orders(data.get("orders", []), me, role, cfg)
                found = None
                for o in visible:
                    a, di = ef.find_attachment(o, fid)
                    if a:
                        found = a
                        break
                if found:
                    abs_path = os.path.join(ef.ATTACH_DIR, found.get("path", ""))
                    if os.path.exists(abs_path):
                        with open(abs_path, "rb") as f:
                            content = f.read()
                        self._send_file(content, found.get("name", "attachment"), "application/octet-stream")
                        return
                self._send_json({"error": "附件不存在或无权访问"}, 404)
                return
            elif path == "/api/project-center/expense-flow-config":
                info = self._session_info()
                if not info:
                    self._send_json({"error": "需要登录"}, 401)
                    return
                if info.get("role") != "admin":
                    self._send_json({"error": "仅管理员可查看审批流配置"}, 403)
                    return
                self._send_json({"config": ef.load_config()})
                return
            elif path == "/api/project-center/cost-profit":
                if not self._is_admin():
                    self._send_json({"error": "仅管理员可查看成本利润"}, 403); return
                key = parse_qs(parsed.query).get("key", [""])[0]
                try:
                    key = int(key)
                except Exception:
                    key = None
                pc = _load_project_center()
                proj = next((p for p in pc.get("projects", []) if p.get("_key") == key), None)
                if proj is None:
                    self._send_json({"error": "项目不存在"}, 404)
                    return
                project_no = (proj.get("id") or proj.get("pre") or "").strip()
                cost_total = 0.0
                cost_by_cat = {}
                cost_entries = []
                if os.path.exists(VIDEO_DATA_FILE):
                    vdata = load_video_data_file()
                    for m in vdata.get("months", {}).values():
                        for vp in m.get("projects", []):
                            if project_no and str(vp.get("project_no", "")).strip() == project_no:
                                for c in vp.get("costs", []):
                                    amt = _pc_num(c.get("amount"))
                                    cat = str(c.get("category", "")).strip() or "其他费用"
                                    cost_total += amt
                                    cost_by_cat[cat] = cost_by_cat.get(cat, 0.0) + amt
                                    cost_entries.append({
                                        "date": c.get("date", ""),
                                        "category": cat,
                                        "subcategory": c.get("subcategory", ""),
                                        "amount": round(amt, 2),
                                        "note": c.get("note", ""),
                                        "staff_name": c.get("staff_name", ""),
                                    })
                expense_total = 0.0
                expense_entries = []
                if os.path.exists(EXPENSE_FILE):
                    edata = ef.load_orders()
                    for o in edata.get("orders", []):
                        for d in o.get("details", []):
                            if project_no and str(d.get("project_no", "")).strip() == project_no:
                                amt = _pc_num(d.get("amount"))
                                expense_total += amt
                                expense_entries.append({
                                    "date": d.get("date", ""),
                                    "type": d.get("cost_type", ""),
                                    "amount": round(amt, 2),
                                    "note": d.get("note", ""),
                                    "person": o.get("applicant", ""),
                                    "status": o.get("status", ""),
                                })
                cost_total += expense_total
                revenue_money = _pc_num(proj.get("money"))
                revenue_income = _pc_num(proj.get("income"))
                base = revenue_income if revenue_income else revenue_money
                profit = round(base - cost_total, 2)
                self._send_json({
                    "project_no": project_no,
                    "money": revenue_money,
                    "income": revenue_income,
                    "cost_total": round(cost_total, 2),
                    "expense_total": round(expense_total, 2),
                    "profit": profit,
                    "cost_by_category": cost_by_cat,
                    "cost_entries": cost_entries,
                    "expense_entries": expense_entries,
                })
                return
            elif path == "/api/video-schedule/task-workbench":
                info = self._session_info() or {}
                role, employee = info.get("role"), info.get("name")
                if role not in ("admin", "viewer") or not employee:
                    self._send_json({"error": "仅内部员工可查看任务确认"}, 403); return
                with _VIDEO_WRITE_LOCK:
                    data = load_video_data_file()
                    if not hrpm_staff.can_access(data, info):
                        self._send_json({"error": "登录账号尚未关联排期人员"}, 403); return
                    if hrpm_tasks.needs_initialization(data):
                        save_video_data_file(data)
                    today = _video_today()
                    tasks = hrpm_tasks.workbench_tasks(data, None if role == "admin" else employee, today)
                    self._send_json({"employee": employee, "is_admin": role == "admin", "today": today, "tasks": tasks, "summary": hrpm_tasks.summarize_tasks(tasks, today), "execution": hrpm_tasks.execution_summary(tasks)})
                return
            elif path == "/api/video-schedule/data":
                if self._is_admin():
                    vdata = get_video_data_enriched()
                else:
                    vdata = hrpm_staff.project_staff_data(_ensure_video_defaults(load_video_data_file()))
                self._send_json(vdata)
                return
            elif path == "/api/video-schedule/integrity-audit":
                if not self._is_admin():
                    self._send_json({"error": "仅管理员可查看数据巡检"}, 403); return
                self._send_json(_video_integrity_audit(load_video_data_file()))
                return
            elif path == "/api/video-schedule/communications":
                if not self._is_admin():
                    self._send_json({"error": "仅管理员可查看内部沟通纪要"}, 403); return
                qs = parse_qs(parsed.query)
                name = qs.get("name", [""])[0].strip()
                month = qs.get("month", [""])[0].strip()
                row = qs.get("row", [""])[0].strip()
                cdata = _load_communications()
                items = cdata.get("communications", [])
                if name:
                    items = [c for c in items if str(c.get("project_name", "")) == name]
                elif month and row:
                    items = [c for c in items if str(c.get("month", "")) == month and str(c.get("row", "")) == row]
                items.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)
                self._send_json({"communications": items})
                return
            elif path == "/api/video-schedule/settlement":
                if not self._is_admin():
                    self._send_json({"error": "仅管理员可查看费用结算"}, 403); return
                month = parse_qs(parsed.query).get("month", [""])[0]
                _info = self._session_info()
                _is_viewer = bool(_info and _info.get("role") != "admin")
                vdata = load_video_data_file()
                months = vdata.get("months", {})
                if month and month not in months:
                    self._send_json({"error": "月份不存在"}, 404)
                    return
                month_keys = [month] if month else sorted(months.keys())
                profiles = vdata.get("staff_profiles", {})
                staff_map = {}
                other_cat = {}
                def _settle_row(name):
                    if name not in staff_map:
                        prof = profiles.get(name, {})
                        staff_map[name] = {"name": name, "employment": prof.get("employment", ""), "days": set(), "amount": 0.0, "cost_entries": []}
                    return staff_map[name]
                for mk in month_keys:
                    mdata = months.get(mk, {})
                    for vp in mdata.get("projects", []):
                        for c in vp.get("costs", []):
                            cat = str(c.get("category", "")).strip() or "其他费用"
                            amt = _pc_num(c.get("amount"))
                            if cat == "人力成本":
                                name = str(c.get("staff_name", "")).strip() or "未署名"
                                r = _settle_row(name)
                                r["amount"] += amt
                                d = str(c.get("date", "")).strip()
                                if d:
                                    r["days"].add(d)
                                r["cost_entries"].append({"date": d, "amount": round(amt, 2), "note": c.get("note", ""), "subcategory": c.get("subcategory", "")})
                            else:
                                r = other_cat.setdefault(cat, {"category": cat, "amount": 0.0, "entries": []})
                                r["amount"] += amt
                                r["entries"].append({"date": str(c.get("date", "")).strip(), "amount": round(amt, 2), "note": c.get("note", "")})
                    for s in mdata.get("staff", []):
                        name = s.get("name", "")
                        if not name:
                            continue
                        for a in s.get("assignments", []):
                            if a.get("kind") == "休假":
                                continue
                            d = str(a.get("date", "")).strip()
                            if d:
                                _settle_row(name)["days"].add(d)
                staff_list = []
                for name, r in staff_map.items():
                    staff_list.append({
                        "name": name,
                        "employment": r["employment"],
                        "days": len(r["days"]),
                        "amount": round(r["amount"], 2),
                        "entry_count": len(r["cost_entries"]),
                    })
                staff_list.sort(key=lambda x: (x["employment"] != "兼职", -(x["amount"] if x["employment"] == "兼职" else x["days"])))
                other_list = [{"category": k, "amount": round(v["amount"], 2), "entry_count": len(v["entries"])} for k, v in other_cat.items()]
                other_list.sort(key=lambda x: -x["amount"])
                if _is_viewer:
                    for _s in staff_list:
                        _s["amount"] = 0.0
                    other_list = []
                self._send_json({"month": month or "all", "staff": staff_list, "other_costs": other_list})
                return
            elif path == "/petro":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(PETRO_FILE, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/api/petro/list":
                data = _load_petro()
                info = self._session_info()
                tasks = _petro_visible_tasks(data, info)
                role = (info or {}).get("role", "")
                if role != "client":
                    for t in tasks:
                        if t.get("status") == "待接单":
                            _petro_decorate(t)
                self._send_json({"tasks": tasks, "role": role})
                return
            elif path.startswith("/api/petro/file/"):
                from urllib.parse import unquote
                info = self._session_info()
                disk_name = unquote(path.rsplit("/", 1)[-1])
                if ".." in disk_name or "/" in disk_name or "\\" in disk_name:
                    self._send_json({"error": "非法路径"}, 400); return
                fp = os.path.join(PETRO_UPLOAD_DIR, disk_name)
                if not os.path.exists(fp):
                    self._send_json({"error": "文件不存在"}, 404); return
                if info and info.get("role") == "client":
                    data = _load_petro()
                    mine = [t for t in data.get("tasks", []) if t.get("client") == info.get("name")]
                    owned = any(disk_name == f.get("path") for t in mine for f in (t.get("files") or []))
                    if not owned:
                        self._send_json({"error": "无权访问"}, 403); return
                with open(fp, "rb") as f:
                    content = f.read()
                import mimetypes
                mt = mimetypes.guess_type(disk_name)[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", mt)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            elif path == "/api/petro/pending":
                info = self._session_info()
                if info and info.get("role") == "client":
                    self._send_json({"pending": [], "total": 0})
                    return
                data = _load_petro()
                pending = [t for t in data.get("tasks", []) if t.get("status") == "待接单"]
                for t in pending:
                    _petro_decorate(t)
                self._send_json({"pending": pending, "total": len(pending)})
                return
            elif path == "/hospital-publish":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(PUBLISH_DASHBOARD_FILE, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/api/hospital-publish/data":
                key = parse_qs(parsed.query).get("hospital", ["renmin"])[0]
                self._send_json(self._load_publish_tracker(key))
                return
            elif path == "/api/export-csv":
                data = load_data()
                output = io.StringIO()
                w = csv.writer(output)
                w.writerow(["客户名", "等级", "来源", "手机号", "婚礼日期", "婚礼类型", "项目编号",
                            "预算", "预付款", "尾款", "返现金额", "主摄", "副摄", "三摄", "快剪师",
                            "最近联系", "回访日期", "回访次数", "活跃度", "项目数", "标签"])
                for c in data["clients"]:
                    best_p = c.get("projects", [{}])[0] if c.get("projects") else {}
                    try:
                        w.writerow([
                            c["name"], c.get("tier", ""), c.get("source", ""), c.get("phone", ""),
                            c.get("wedding_date", ""), c.get("wedding_type", ""), best_p.get("project_id", ""),
                            c.get("total_value", 0), best_p.get("prepayment", 0), best_p.get("final_payment", 0),
                            best_p.get("cashback", 0), best_p.get("photographer_1", ""), best_p.get("photographer_2", ""), best_p.get("photographer_3", ""), best_p.get("quick_editor", ""),
                            c.get("last_contact_date", ""),
                            c.get("next_revisit_date", ""), c.get("revisit_count", 0),
                            get_activity_score(c), len(c.get("projects", [])),
                            ",".join(c.get("tags", []))
                        ])
                    except: pass
                csv_bytes = output.getvalue().encode("utf-8-sig")
                self._send_file(csv_bytes, "客户数据导出.csv", "text/csv; charset=utf-8")
            elif path == "/inv":
                inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
                inv_file = os.path.join(inv_dir, "灯光库存看板.html")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(inv_file, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path == "/inv2":
                inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
                inv_file = os.path.join(inv_dir, "灯光库存看板.html")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                with open(inv_file, "rb") as f:
                    content = f.read()
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            elif path.startswith("/inventory/"):
                import mimetypes
                from urllib.parse import unquote
                safe_path = os.path.normpath(unquote(path.replace("/inventory/", "", 1)))
                inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
                full_path = os.path.join(inv_dir, safe_path)
                if not full_path.startswith(inv_dir):
                    self._send_json({"error": "Forbidden"}, 403)
                    return
                if os.path.isfile(full_path):
                    mime, _ = mimetypes.guess_type(full_path)
                    with open(full_path, "rb") as f:
                        content = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "application/octet-stream")
                    self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                    self.send_header("Pragma", "no-cache")
                    self.send_header("Expires", "0")
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                elif os.path.isdir(full_path):
                    files = [f for f in os.listdir(full_path) if not f.startswith(".")]
                    html = "<html><body><h2>恩万库存</h2><ul>"
                    for f in files:
                        html += f'<li><a href="{f}">{f}</a></li>'
                    html += "</ul></body></html>"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(html.encode())
                else:
                    self._send_json({"error": "Not found"}, 404)
            elif path == "/api/inventory/versions":
                import re
                inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
                memo_file = os.path.join(inv_dir, "inventory_MEMORY.md")
                data_file = os.path.join(inv_dir, "灯光库存_data.json")
                if os.path.exists(memo_file):
                    with open(memo_file, encoding="utf-8") as f:
                        memo = f.read()
                    hist = [{"version": m.group(1), "time": m.group(2)} for m in re.finditer(r"### v([\d.]+) — ([\d\-\: ]+)", memo)]
                    vs = re.findall(r"### v([\d.]+)", memo)
                    cur = vs[-1] if vs else "1.0"
                else:
                    hist, cur = [], "1.0"
                self._send_json({"current": cur, "history": hist})
            elif path.startswith("/api/inventory/restore"):
                qs = parse_qs(urlparse(self.path).query)
                ver = qs.get("version", [""])[0]
                if not ver:
                    self._send_json({"error": "需要 version 参数"}, 400)
                    return
                inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
                bak = os.path.join(inv_dir, f"灯光库存_data_v{ver}.json.bak")
                if not os.path.exists(bak):
                    self._send_json({"error": f"未找到 v{ver} 的备份"}, 404)
                    return
                data_file = os.path.join(inv_dir, "灯光库存_data.json")
                import shutil
                shutil.copy2(bak, data_file)
                self._send_json({"success": True, "version": ver})
            elif path.startswith("/api/"):
                self._send_json({"error": "Not found"}, 404)
            else:
                # 未知路径兜底 → 返回仪表板
                self._send_html(DASHBOARD_FILE)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)
    
    def _send_html(self, path):
        if not os.path.exists(path):
            self._send_json({"error": "File not found"}, 404)
            return
        with open(path, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_static_file(self, path):
        rel = path[len("/static/"):]
        if ".." in rel or rel.startswith("/"):
            self._send_json({"error": "bad path"}, 400)
            return
        fp = os.path.join(CRM_DIR, "static", rel)
        if not os.path.isfile(fp):
            self._send_json({"error": "not found"}, 404)
            return
        low = rel.lower()
        ctype = "application/octet-stream"
        if low.endswith(".png"): ctype = "image/png"
        elif low.endswith(".jpg") or low.endswith(".jpeg"): ctype = "image/jpeg"
        elif low.endswith(".gif"): ctype = "image/gif"
        elif low.endswith(".svg"): ctype = "image/svg+xml"
        elif low.endswith(".webp"): ctype = "image/webp"
        elif low.endswith(".ico"): ctype = "image/x-icon"
        elif low.endswith(".html"): ctype = "text/html; charset=utf-8"
        elif low.endswith(".json"): ctype = "application/json"
        with open(fp, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        path = urlparse(self.path).path
        # Lock the entire read-modify-write request, including linked platforms.
        if (path.startswith(("/api/video-schedule/", "/api/petro/", "/api/project-center/"))
                or _tp_of_path(path)):
            with _VIDEO_WRITE_LOCK:
                try:
                    return self._do_post_impl()
                except _VideoSyncConflict as exc:
                    return self._send_json({"error": str(exc)}, 409)
        return self._do_post_impl()

    def _do_post_impl(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/qicai"):
            self._proxy_qicai(path)
            return

        # ─── 登录（统一账号体系：姓名 + 密码）───
        if path == "/login":
            cl = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(cl).decode("utf-8")
            params = parse_qs(raw)
            user = params.get("username", [""])[0].strip()
            pw = params.get("password", [""])[0].strip()
            self._do_unified_login(user, pw, "/")
            return

        # ─── 医院账号运营发布台账独立登录（在读取 body 之前处理）───
        if path == "/hospital-login":
            cl = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(cl).decode("utf-8")
            params = parse_qs(raw)
            user = params.get("username", [""])[0].strip()
            pw = params.get("password", [""])[0].strip()
            if (HOSPITAL_AUTH_USER and HOSPITAL_AUTH_PASS
                    and secrets.compare_digest(user.encode("utf-8"), HOSPITAL_AUTH_USER.encode("utf-8"))
                    and secrets.compare_digest(pw.encode("utf-8"), HOSPITAL_AUTH_PASS.encode("utf-8"))):
                tok = secrets.token_hex(32)
                hospital_active_tokens.add(tok)
                self.send_response(302)
                self.send_header("Set-Cookie", f"hospital_token={tok}; Path=/; Max-Age=15552000; SameSite=Lax")
                self.send_header("Location", "/hospital-publish")
                self.end_headers()
            else:
                self.send_response(302)
                self.send_header("Location", "/hospital-publish?e=" + quote("用户名或密码错误"))
                self.end_headers()
            return

        # ─── 视频部 HRPM 登录（统一账号体系）───
        if path == "/video-login":
            cl = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(cl).decode("utf-8")
            params = parse_qs(raw)
            user = params.get("username", [""])[0].strip()
            pw = params.get("password", [""])[0].strip()
            self._do_unified_login(user, pw, "/video-schedule")
            return

        # ─── 恩万传媒一体化运营平台(EOS) 登录（统一账号体系）───
        if path == "/eos-login":
            cl = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(cl).decode("utf-8")
            params = parse_qs(raw)
            user = params.get("username", [""])[0].strip()
            pw = params.get("password", [""])[0].strip()
            self._do_unified_login(user, pw, "/project-center")
            return

        # ─── 改密（需已登录）───
        if path == "/change-password":
            info = self._session_info()
            if not info:
                self._send_json({"error": "需要登录"}, 401)
                return
            if info.get("name") not in ("员工34", "员工12", "员工20"):
                self._send_json({"error": "只有员工34/员工12/员工20可改密码"}, 403)
                return
            body = self._read_body()
            new_pw = str(body.get("new_pw", "") or "")
            if not _is_strong_pw(new_pw):
                self._send_json({"error": "密码需≥8位，且含大写字母+小写字母+数字+特殊字符"}, 400)
                return
            u = _load_users()
            name = info.get("name")
            if name not in u["users"]:
                self._send_json({"error": "账号不存在"}, 404)
                return
            u["users"][name]["pw_hash"] = _hash_pw(u["salt"], new_pw)
            u["users"][name]["must_change"] = False
            _save_users(u)
            self._send_json({"success": True})
            return

        # ─── 用户管理接口（仅管理员）───
        # ─── 员工编辑自己的电话/邮箱（保存到花名册，全员同步）───
        if path == "/api/staff-profiles/update":
            import shutil as _sh, re as _re
            info = self._session_info()
            if not info:
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                cl = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(cl).decode("utf-8"))
            except Exception:
                self._send_json({"error": "请求格式错误"}, 400)
                return
            me = info.get("name")
            target = str(body.get("name") or me).strip()
            is_mgr = me in ("员工34", "员工12", "员工20")
            if target != me and not is_mgr:
                self._send_json({"error": "只能修改自己的资料"}, 403)
                return
            _spp = os.path.join(CRM_DIR, "staff_profiles.json")
            try:
                _sp = json.load(open(_spp, encoding="utf-8"))
            except Exception:
                self._send_json({"error": "数据未初始化"}, 500)
                return
            _emp = next((e for e in _sp.get("employees", []) if e.get("name") == target), None)
            if not _emp:
                self._send_json({"error": "员工不存在"}, 404)
                return
            if "phones" in body:
                _ph = body.get("phones")
                if isinstance(_ph, list):
                    _ph = [str(x).strip() for x in _ph if str(x).strip()]
                elif isinstance(_ph, str):
                    _ph = [x.strip() for x in _re.split(r"[,，/、\s]+", _ph) if x.strip()]
                else:
                    _ph = []
                _emp["phones"] = _ph
            if "email" in body:
                _emp["email"] = str(body.get("email") or "").strip()
            try:
                _t2 = datetime.now().strftime("%Y%m%d_%H%M%S")
                _sh.copy2(_spp, _spp + ".bak." + _t2)
                _tmp = _spp + ".tmp"
                with open(_tmp, "w", encoding="utf-8") as _f:
                    json.dump(_sp, _f, ensure_ascii=False, indent=2)
                os.replace(_tmp, _spp)
            except Exception as _e:
                self._send_json({"error": "写入失败: " + str(_e)}, 500)
                return
            self._send_json({"ok": True, "name": target, "phones": _emp.get("phones", []), "email": _emp.get("email", "")})
            return

        if path == "/api/users/add":
            if not self._is_user_manager():
                self._send_json({"error": "仅员工34/员工12可操作"}, 403)
                return
            body = self._read_body()
            name = str(body.get("name", "")).strip()
            role = body.get("role", "viewer")
            if not name:
                self._send_json({"error": "姓名不能为空"}, 400)
                return
            if role not in ("admin", "viewer", "client"):
                role = "viewer"
            department = str(body.get("department", "") or "")
            if department and department not in self.DEPARTMENTS:
                self._send_json({"error": "职位不在可选项中"}, 400)
                return
            u = _load_users()
            if name in u["users"]:
                self._send_json({"error": "该姓名账号已存在"}, 400)
                return
            new_pw = str(body.get("password", "") or "")
            if not _is_strong_pw(new_pw):
                self._send_json({"error": "密码需≥8位，且含大写字母+小写字母+数字+特殊字符"}, 400)
                return
            u["users"][name] = {"pw_hash": _hash_pw(u["salt"], new_pw), "role": role,
                                "must_change": False, "enabled": True,
                                "department": department,
                                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
            _save_users(u)
            self._send_json({"success": True})
            return

        if path == "/api/users/action":
            if not self._is_user_manager():
                self._send_json({"error": "仅员工34/员工12可操作"}, 403)
                return
            body = self._read_body()
            action = body.get("action")
            name = str(body.get("name", "")).strip()
            u = _load_users()
            if name not in u["users"]:
                self._send_json({"error": "账号不存在"}, 404)
                return
            info = self._session_info() or {}
            if name == info.get("name") and action != "set-dept":
                self._send_json({"error": "不能操作自己的账号"}, 400)
                return
            if action == "toggle":
                u["users"][name]["enabled"] = not u["users"][name].get("enabled", True)
            elif action == "reset":
                if info.get("name") not in ("员工34", "员工12", "员工20"):
                    self._send_json({"error": "只有员工34/员工12/员工20可重置密码"}, 403)
                    return
                new_pw = str(body.get("new_pw", "") or "")
                if not _is_strong_pw(new_pw):
                    self._send_json({"error": "密码需≥8位，且含大写字母+小写字母+数字+特殊字符"}, 400)
                    return
                u["users"][name]["pw_hash"] = _hash_pw(u["salt"], new_pw)
                u["users"][name]["must_change"] = False
                _save_users(u)
                self._send_json({"success": True})
                return
            elif action == "delete":
                del u["users"][name]
            elif action == "set-dept":
                dept = str(body.get("department", "") or "")
                if dept and dept not in self.DEPARTMENTS:
                    self._send_json({"error": "职位不在可选项中"}, 400)
                    return
                u["users"][name]["department"] = dept
                _save_users(u)
                self._send_json({"success": True})
                return
            else:
                self._send_json({"error": "未知操作"}, 400)
                return
            _save_users(u)
            self._send_json({"success": True})
            return

        # ─── 账号权限管理（仅管理员）───
        if path == "/api/users/permissions":
            if not self._is_user_manager():
                self._send_json({"error": "仅员工34/员工12可操作"}, 403)
                return
            if self.command == "GET":
                qs = parse_qs(urlparse(self.path).query)
                name = qs.get("name", [""])[0]
                u = _load_users()
                if name not in u["users"]:
                    self._send_json({"error": "账号不存在"}, 404)
                    return
                self._send_json({"name": name, "permissions": u["users"][name].get("permissions", {})})
                return
            body = self._read_body()
            name = str(body.get("name", "")).strip()
            perms = body.get("permissions", {}) or {}
            u = _load_users()
            if name not in u["users"]:
                self._send_json({"error": "账号不存在"}, 404)
                return
            clean = {k: v for k, v in perms.items() if v in ("hidden", "r", "rw")}
            u["users"][name]["permissions"] = clean
            _save_users(u)
            self._send_json({"success": True})
            return

        # ─── 场地档案 ───
        if path == "/api/venue/venue-save":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可编辑"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            data = _load_venues()
            venues = data.get("venues", [])
            vid = str(body.get("id") or "").strip()
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            def _g(k):
                return str(body.get(k, "") or "").strip()
            fields = {k: _g(k) for k in ("name", "address", "contact", "contact_phone",
                                         "size_length", "size_width", "size_height",
                                         "hanging", "power", "power_location", "access",
                                         "work_time", "notes")}
            if not fields["name"]:
                self._send_json({"error": "请填场地名称"}, 400); return
            if vid:
                v = next((x for x in venues if x.get("id") == vid), None)
                if v is None:
                    self._send_json({"error": "场地不存在"}, 404); return
                v.update(fields); v["updated_at"] = now
            else:
                v = dict(fields)
                v["id"] = secrets.token_hex(6)
                v["cases"] = []; v["files"] = []
                v["created_at"] = now; v["updated_at"] = now
                venues.append(v)
            _save_venues(data)
            self._send_json({"success": True, "venue": v})
            return

        if path == "/api/venue/venue-delete":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可编辑"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            vid = str(body.get("id") or "").strip()
            data = _load_venues()
            venues = data.get("venues", [])
            idx = next((i for i, x in enumerate(venues) if x.get("id") == vid), -1)
            if idx < 0:
                self._send_json({"error": "场地不存在"}, 404); return
            v = venues.pop(idx)
            for f in (v.get("files") or []):
                _venue_unlink(f.get("path"))
            for c in (v.get("cases") or []):
                for f in (c.get("files") or []):
                    _venue_unlink(f.get("path"))
            _save_venues(data)
            self._send_json({"success": True})
            return

        if path == "/api/venue/case-save":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可编辑"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            vid = str(body.get("venue_id") or "").strip()
            cid = str(body.get("id") or "").strip()
            data = _load_venues()
            v = next((x for x in data.get("venues", []) if x.get("id") == vid), None)
            if v is None:
                self._send_json({"error": "场地不存在"}, 404); return
            cases = v.setdefault("cases", [])
            eq = []
            for e in (body.get("equipment") or []):
                if not isinstance(e, dict):
                    continue
                o = {"name": str(e.get("name", "") or "").strip(),
                     "model": str(e.get("model", "") or "").strip(),
                     "qty": str(e.get("qty", "") or "").strip(),
                     "unit": str(e.get("unit", "") or "").strip()}
                if o["name"] or o["model"] or o["qty"] or o["unit"]:
                    eq.append(o)
            fields = {"date": str(body.get("date", "") or "").strip(),
                      "type": str(body.get("type", "") or "").strip(),
                      "setup": str(body.get("setup", "") or "").strip(),
                      "notes": str(body.get("notes", "") or "").strip(),
                      "equipment": eq}
            if cid:
                c = next((x for x in cases if x.get("id") == cid), None)
                if c is None:
                    self._send_json({"error": "案例不存在"}, 404); return
                c.update(fields)
            else:
                c = dict(fields)
                c["id"] = secrets.token_hex(6)
                c["files"] = []
                cases.append(c)
            _save_venues(data)
            self._send_json({"success": True, "case": c})
            return

        if path == "/api/venue/case-delete":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可编辑"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            vid = str(body.get("venue_id") or "").strip()
            cid = str(body.get("id") or "").strip()
            data = _load_venues()
            v = next((x for x in data.get("venues", []) if x.get("id") == vid), None)
            if v is None:
                self._send_json({"error": "场地不存在"}, 404); return
            cases = v.setdefault("cases", [])
            idx = next((i for i, x in enumerate(cases) if x.get("id") == cid), -1)
            if idx < 0:
                self._send_json({"error": "案例不存在"}, 404); return
            c = cases.pop(idx)
            for f in (c.get("files") or []):
                _venue_unlink(f.get("path"))
            _save_venues(data)
            self._send_json({"success": True})
            return

        if path == "/api/venue/upload":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可上传"}, 403); return
            fields, files = self._read_multipart()
            if not files:
                self._send_json({"error": "未收到文件"}, 400); return
            vid = str(fields.get("venue_id") or "").strip()
            cid = str(fields.get("case_id") or "").strip()
            data = _load_venues()
            v = next((x for x in data.get("venues", []) if x.get("id") == vid), None)
            if v is None:
                self._send_json({"error": "场地不存在"}, 404); return
            if cid:
                c = next((x for x in v.setdefault("cases", []) if x.get("id") == cid), None)
                if c is None:
                    self._send_json({"error": "案例不存在"}, 404); return
                bucket = c.setdefault("files", [])
            else:
                bucket = v.setdefault("files", [])
            os.makedirs(VENUE_UPLOAD_DIR, exist_ok=True)
            import re as _re
            saved = []
            for f in files:
                fn = str(f.get("filename") or "file")
                safe_fn = _re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', fn)
                disk_name = secrets.token_hex(8) + "_" + safe_fn
                with open(os.path.join(VENUE_UPLOAD_DIR, disk_name), "wb") as fp:
                    fp.write(f.get("data") or b"")
                rec = {"name": fn, "path": disk_name, "size": len(f.get("data") or b""),
                       "ctype": f.get("content_type") or ""}
                bucket.append(rec)
                saved.append(rec)
            _save_venues(data)
            self._send_json({"success": True, "files": saved})
            return

        if path == "/api/venue/file-delete":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可操作"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            vid = str(body.get("venue_id") or "").strip()
            cid = str(body.get("case_id") or "").strip()
            disk = str(body.get("path") or "").strip()
            data = _load_venues()
            v = next((x for x in data.get("venues", []) if x.get("id") == vid), None)
            if v is None:
                self._send_json({"error": "场地不存在"}, 404); return
            if cid:
                c = next((x for x in v.setdefault("cases", []) if x.get("id") == cid), None)
                if c is None:
                    self._send_json({"error": "案例不存在"}, 404); return
                bucket = c.setdefault("files", [])
            else:
                bucket = v.setdefault("files", [])
            idx = next((i for i, x in enumerate(bucket) if x.get("path") == disk), -1)
            if idx < 0:
                self._send_json({"error": "附件不存在"}, 404); return
            bucket.pop(idx)
            _venue_unlink(disk)
            _save_venues(data)
            self._send_json({"success": True})
            return

        # ─── 石化任务发布平台 ───
        if path == "/api/petro/upload":
            info = self._session_info()
            if not info or info.get("role") not in ("client", "admin"):
                self._send_json({"error": "无上传权限"}, 403); return
            fields, files = self._read_multipart()
            if not files:
                self._send_json({"error": "未收到文件"}, 400); return
            os.makedirs(PETRO_UPLOAD_DIR, exist_ok=True)
            import re as _re
            saved = []
            for f in files:
                fn = str(f.get("filename") or "file")
                safe_fn = _re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', fn)
                disk_name = secrets.token_hex(8) + "_" + safe_fn
                with open(os.path.join(PETRO_UPLOAD_DIR, disk_name), "wb") as fp:
                    fp.write(f.get("data") or b"")
                saved.append({"name": fn, "path": disk_name, "size": len(f.get("data") or b"")})
            self._send_json({"success": True, "files": saved})
            return

        if path == "/api/petro/publish":
            info = self._session_info()
            if not info:
                self._send_json({"error": "需要登录"}, 401); return
            if info.get("role") not in ("client", "admin"):
                self._send_json({"error": "无发布权限"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            data = _load_petro()
            tasks = data.get("tasks", [])
            maxkey = max([t.get("_key", 0) for t in tasks], default=0)
            seq = int(data.get("seq", 1))
            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            def _g(k):
                return str(body.get(k, "") or "").strip()
            def _bl(k):
                return [str(x).strip() for x in ((body.get("brief") or {}).get(k) or []) if str(x).strip()]
            def _bs(k):
                return str((body.get("brief") or {}).get(k) or "").strip()
            category = _g("category")
            if category not in PETRO_CATEGORIES:
                category = "日常任务"
            task = {
                "_key": maxkey + 1, "created_at": now_ts, "updated_at": now_ts,
                "client": info.get("name", ""), "status": "待接单", "notified": False, "notified_group": False, "assignments": [],
                "category": category,
                "name": _petro_task_name(_g("name")), "task_type": _g("task_type"),
                "shoot_date": _g("shoot_date"),
                "photographer_count": _g("photographer_count"), "content": _g("content"),
                "post_types": [str(p).strip() for p in (body.get("post_types") or []) if str(p).strip()],
                "post_note": _g("post_note"), "deadline": _g("deadline"),
                "platform": _g("platform"), "arrival_time": _g("arrival_time"),
                "location": _g("location"), "contact_name": _g("contact_name"),
                "contact_phone": _g("contact_phone"), "shoot_days": _g("shoot_days"),
                "files": (body.get("files") or []),
            }
            if category == "项目制作":
                task["brief"] = {
                    "project_types": _bl("project_types"),
                    "purpose": _bl("purpose"),
                    "duration": _bs("duration"), "aspect_ratio": _bs("aspect_ratio"),
                    "resolution": _bs("resolution"), "delivery_format": _bs("delivery_format"),
                    "narration": _bs("narration"), "voice_style": _bs("voice_style"),
                    "language": _bs("language"), "music": _bs("music"),
                    "need_shoot": _bs("need_shoot"), "materials": _bl("materials"),
                    "script_status": _bs("script_status"), "budget": _bs("budget"),
                }
                if not task["name"]:
                    self._send_json({"error": "请填写项目名称"}, 400); return
                if not task["brief"]["project_types"]:
                    self._send_json({"error": "请选择项目类型"}, 400); return
                if not task["brief"]["purpose"]:
                    self._send_json({"error": "请选择预期用途"}, 400); return
                if not task["content"]:
                    self._send_json({"error": "请填写大致内容/主题"}, 400); return
                if not task["deadline"]:
                    self._send_json({"error": "请填写期望交片时间"}, 400); return
                tasks.insert(0, task)
                data["tasks"] = tasks
                data["seq"] = seq + 1
                _save_petro(data)
                self._send_json({"success": True, "task": task})
                return
            tt = task["task_type"]
            if tt not in PETRO_TASK_TYPES:
                tt = "纯拍摄" if task["shoot_date"] else "纯后期"
                task["task_type"] = tt
            if not task["name"]:
                self._send_json({"error": "请填写项目名称"}, 400); return
            if "拍摄" in tt and not task["shoot_date"]:
                self._send_json({"error": "选择了拍摄，请填写拍摄日期"}, 400); return
            if "后期" in tt:
                if not task["post_types"]:
                    self._send_json({"error": "选择了后期，请勾选后期类型（剪辑/平面制作/包装动画）"}, 400); return
                if not task["deadline"]:
                    self._send_json({"error": "选择了后期，请填写交片时间"}, 400); return
            tasks.insert(0, task)
            data["tasks"] = tasks
            data["seq"] = seq + 1
            _save_petro(data)
            self._send_json({"success": True, "task": task})
            return

        if path == "/api/petro/assign":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可操作"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            key = int(body.get("key", 0) or 0)
            data = _load_petro()
            task = next((t for t in data.get("tasks", []) if t.get("_key") == key), None)
            if not task:
                self._send_json({"error": "任务不存在"}, 404); return
            if task.get("status") == "已安排" and task.get("hrpm_refs") and not task.get("pending_resync"):
                self._send_json({"success": True, "task": task, "written": task["hrpm_refs"]}); return
            if task.get("status") != "待接单" or task.get("hrpm_refs"):
                self._send_json({"error": "任务已接单或状态不允许，请使用同步操作"}, 409); return
            written = []
            if task.get("category", "日常任务") == "项目制作":
                written = _petro_write_hrpm_project(task)
            else:
                tt = task.get("task_type", "")
                if not tt:
                    tt = "纯拍摄" if task.get("shoot_date") else "纯后期"
                    task["task_type"] = tt
                if "拍摄" in tt:
                    written += _petro_write_hrpm(task)
                if "后期" in tt:
                    written += _petro_write_hrpm_post(task)
            task["assignments"] = written
            task["hrpm_refs"] = written
            task["status"] = "已安排"
            task["pending_resync"] = False
            task["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _save_petro(data)
            self._send_json({"success": True, "task": task, "written": written})
            return

        if path == "/api/petro/status":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可操作"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            key = int(body.get("key", 0) or 0)
            status = str(body.get("status", "")).strip()
            if status not in PETRO_STATUS:
                self._send_json({"error": "状态无效"}, 400); return
            data = _load_petro()
            task = next((t for t in data.get("tasks", []) if t.get("_key") == key), None)
            if not task:
                self._send_json({"error": "任务不存在"}, 404); return
            task["status"] = status
            task["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _save_petro(data)
            self._send_json({"success": True, "task": task})
            return

        if path == "/api/petro/edit":
            info = self._session_info()
            if not info:
                self._send_json({"error": "需要登录"}, 401); return
            if info.get("role") not in ("client", "admin"):
                self._send_json({"error": "无修改权限"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            key = int(body.get("key", 0) or 0)
            data = _load_petro()
            task = next((t for t in data.get("tasks", []) if t.get("_key") == key), None)
            if not task:
                self._send_json({"error": "任务不存在"}, 404); return
            if info.get("role") == "client" and task.get("client") != info.get("name"):
                self._send_json({"error": "只能修改自己发布的任务"}, 403); return
            if task.get("status") in ("已完成", "已取消"):
                self._send_json({"error": "该状态的任务不可修改"}, 400); return
            def _g(k):
                return str(body.get(k, "") or "").strip()
            def _bl(k):
                return [str(x).strip() for x in ((body.get("brief") or {}).get(k) or []) if str(x).strip()]
            def _bs(k):
                return str((body.get("brief") or {}).get(k) or "").strip()
            category = _g("category")
            if category not in PETRO_CATEGORIES:
                category = "日常任务"
            if category == "项目制作":
                if not _g("name"):
                    self._send_json({"error": "请填写项目名称"}, 400); return
                if not _bl("project_types"):
                    self._send_json({"error": "请选择项目类型"}, 400); return
                if not _bl("purpose"):
                    self._send_json({"error": "请选择预期用途"}, 400); return
                if not _g("content"):
                    self._send_json({"error": "请填写大致内容/主题"}, 400); return
                if not _g("deadline"):
                    self._send_json({"error": "请填写期望交片时间"}, 400); return
                task["category"] = "项目制作"
                task["name"] = _petro_task_name(_g("name"))
                task["content"] = _g("content")
                task["deadline"] = _g("deadline")
                task["contact_name"] = _g("contact_name")
                task["contact_phone"] = _g("contact_phone")
                task["brief"] = {
                    "project_types": _bl("project_types"),
                    "purpose": _bl("purpose"),
                    "duration": _bs("duration"), "aspect_ratio": _bs("aspect_ratio"),
                    "resolution": _bs("resolution"), "delivery_format": _bs("delivery_format"),
                    "narration": _bs("narration"), "voice_style": _bs("voice_style"),
                    "language": _bs("language"), "music": _bs("music"),
                    "need_shoot": _bs("need_shoot"), "materials": _bl("materials"),
                    "script_status": _bs("script_status"), "budget": _bs("budget"),
                }
                if "files" in body:
                    task["files"] = body.get("files") or []
                now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                task["updated_at"] = now_ts
                task["updated_by"] = info.get("name", "")
                task["edited"] = True
                task["notified"] = False
                task["notified_group"] = False
                if task.get("status") == "已安排":
                    task["pending_resync"] = True
                _save_petro(data)
                self._send_json({"success": True, "task": task})
                return
            new_tt = _g("task_type")
            if new_tt not in PETRO_TASK_TYPES:
                new_tt = "纯拍摄" if _g("shoot_date") else "纯后期"
            if not _g("name"):
                self._send_json({"error": "请填写项目名称"}, 400); return
            if "拍摄" in new_tt and not _g("shoot_date"):
                self._send_json({"error": "选择了拍摄，请填写拍摄日期"}, 400); return
            post_types = [str(p).strip() for p in (body.get("post_types") or []) if str(p).strip()]
            if "后期" in new_tt:
                if not post_types:
                    self._send_json({"error": "选择了后期，请勾选后期类型"}, 400); return
                if not _g("deadline"):
                    self._send_json({"error": "选择了后期，请填写交片时间"}, 400); return
            task["category"] = "日常任务"
            task["name"] = _petro_task_name(_g("name"))
            task["task_type"] = new_tt
            task["shoot_date"] = _g("shoot_date")
            task["photographer_count"] = _g("photographer_count")
            task["content"] = _g("content")
            task["post_types"] = post_types
            task["post_note"] = _g("post_note")
            task["deadline"] = _g("deadline")
            task["platform"] = _g("platform")
            task["arrival_time"] = _g("arrival_time")
            task["location"] = _g("location")
            task["contact_name"] = _g("contact_name")
            task["contact_phone"] = _g("contact_phone")
            task["shoot_days"] = _g("shoot_days")
            if "files" in body:
                task["files"] = body.get("files") or []
            now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            task["updated_at"] = now_ts
            task["updated_by"] = info.get("name", "")
            task["edited"] = True
            task["notified"] = False
            task["notified_group"] = False
            if task.get("status") == "已安排":
                task["pending_resync"] = True
            _save_petro(data)
            self._send_json({"success": True, "task": task})
            return

        if path == "/api/petro/resync":
            info = self._session_info()
            if not info or info.get("role") != "admin":
                self._send_json({"error": "仅管理员可操作"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            key = int(body.get("key", 0) or 0)
            data = _load_petro()
            task = next((t for t in data.get("tasks", []) if t.get("_key") == key), None)
            if not task:
                self._send_json({"error": "任务不存在"}, 404); return
            _petro_clear_hrpm_refs(task.get("hrpm_refs") or [])
            written = []
            if task.get("category", "日常任务") == "项目制作":
                written = _petro_write_hrpm_project(task)
            else:
                tt = task.get("task_type", "")
                if not tt:
                    tt = "纯拍摄" if task.get("shoot_date") else "纯后期"
                    task["task_type"] = tt
                if "拍摄" in tt:
                    written += _petro_write_hrpm(task)
                if "后期" in tt:
                    written += _petro_write_hrpm_post(task)
            task["hrpm_refs"] = written
            task["assignments"] = written
            task["pending_resync"] = False
            task["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _save_petro(data)
            self._send_json({"success": True, "task": task, "written": written})
            return

        # ─── 采一 / 采四 任务发布平台（白名单 4 人全权：发布/编辑/接单/同步/改状态）───
        _tpf = _tp_of_path(path)
        if _tpf:
            self._tp_post(path, _tpf)
            return

        # ─── 写操作统一角色拦截：除医院系统外，所有 POST 写操作要求 admin ───
        # 例外：EOS 费用报销端点自带逐节点权限校验（员工提交/审批人审批/出纳打款），不走统一 admin 拦截
        if not path.startswith("/api/hospital-publish/") and not path.startswith("/api/project-center/expense-"):
            info = self._session_info()
            if info and info.get("role") != "admin":
                self._send_json({"error": "只读账号无编辑权限，请联系管理员"}, 403)
                return

        # ─── 库存保存（已下架，需登录）───
        if path == "/api/inventory/save":
            if not self._check_auth():
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                data = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400)
                return
            inv_dir = os.path.expanduser("~/hermes-output/恩万库存")
            data_file = os.path.join(inv_dir, "灯光库存_data.json")
            memo_file = os.path.join(inv_dir, "inventory_MEMORY.md")
            # 读取当前版本号
            import re, shutil
            cur = "1.0"
            if os.path.exists(memo_file):
                with open(memo_file, encoding="utf-8") as f:
                    memo = f.read()
                vs = re.findall(r"### v([\d.]+)", memo)
                cur = vs[-1] if vs else "1.0"
            mj, mn = map(int, cur.split("."))
            nv = f"{mj}.{mn+1}"
            # 备份
            bak = os.path.join(inv_dir, f"灯光库存_data_v{nv}.json.bak")
            if os.path.exists(data_file):
                shutil.copy2(data_file, bak)
            # 写入
            with open(data_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            ts = datetime.now().strftime("%Y-%m-%d %H:%M")
            with open(memo_file, "a", encoding="utf-8") as f:
                f.write(f"\n### v{nv} — {ts}\n- ✅ 用户保存\n- 备份: `灯光库存_data_v{nv}.json.bak`\n")
            self._send_json({"success": True, "version": nv})
            return

        # ─── 医院账号发布统计保存（两家医院独立数据，独立登录）───
        if path == "/api/hospital-publish/save":
            if not self._check_hospital_auth():
                self._require_hospital_auth(api=True)
                return
            try:
                body = self._read_body()
                key = body.get("hospital_key") or parse_qs(parsed.query).get("hospital", ["renmin"])[0]
                clean = self._save_publish_tracker(body, key)
                self._send_json({"success": True, "data": clean})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        # ─── 恩万传媒一体化运营平台 EOS（独立登录）───
        if path == "/api/project-center/add":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400)
                return
            data = _load_project_center()
            projects = data.get("projects", [])
            maxkey = max([p.get("_key", 0) for p in projects], default=0)
            seq = int(data.get("seq", 512))
            preno = "Y" + datetime.now().strftime("%Y-%m") + "-" + str(seq).zfill(4)
            proj = {
                "_key": maxkey + 1,
                "pre": preno, "id": "", "sale": "",
                "date": str(body.get("date", "")),
                "type": str(body.get("type", "")),
                "client": str(body.get("client", "")),
                "sales": str(body.get("sales", "") or "当前销售"),
                "company": str(body.get("company", "") or "任丘恩万"),
                "name": str(body.get("name", "")),
                "brief": str(body.get("brief", "") or "未填写补充说明。"),
                "delivery": str(body.get("delivery", "")),
                "requirements": str(body.get("requirements", "")),
                "annual": str(body.get("annual", "")),
                "money": _pc_num(body.get("money")),
                "income": 0,
                "due": str(body.get("due", "")),
                "status": "manager", "label": "待经理审核",
            }
            projects.insert(0, proj)
            data["projects"] = projects
            data["seq"] = seq + 1
            notices = data.get("notices", [])
            notices.insert(0, {"title": "销售提交预立项", "text": preno + " 已自动推送至经理审核队列。"})
            data["notices"] = notices[:10]
            _save_project_center(data)
            self._send_json({"success": True, "data": data, "new_key": proj["_key"]})
            return

        if path == "/api/project-center/action":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400)
                return
            key = body.get("key")
            action = body.get("action")
            reason = str(body.get("reason", ""))
            try:
                key = int(key)
            except Exception:
                key = None
            data = _load_project_center()
            projects = data.get("projects", [])
            proj = next((p for p in projects if p.get("_key") == key), None)
            if proj is None:
                self._send_json({"error": "项目不存在"}, 404)
                return
            notices = data.get("notices", [])
            if action == "toFinance":
                proj["status"] = "finance"; proj["label"] = "待财务发号"
                notices.insert(0, {"title": "经理审核已通过", "text": (proj.get("id") or proj.get("pre")) + " 已自动发送至财务发号队列。"})
            elif action == "issue":
                pre = proj.get("pre", "") or ""
                if pre.startswith("Y"):
                    newid = pre[1:]  # 预立项转正：去掉 Y 前缀，编号一一对应
                else:
                    seq = int(data.get("seq", 512))
                    newid = datetime.now().strftime("%Y-%m") + "-" + str(seq).zfill(4)
                    data["seq"] = seq + 1
                proj["id"] = newid; proj["sale"] = "成功"; proj["status"] = "delivery"; proj["label"] = "已正式立项"
                notices.insert(0, {"title": "财务已发正式项目号", "text": (proj.get("pre") or "") + " 已转为 " + newid + "，并同步进入项目台账。"})
            elif action == "return":
                proj["status"] = "returned"; proj["label"] = "退回补充"; proj["returnNote"] = reason or "请补充完整信息后重新提交。"
                notices.insert(0, {"title": "预立项已退回", "text": (proj.get("id") or proj.get("pre")) + " 已退回销售补充：" + proj["returnNote"]})
            elif action == "cancel":
                ctype = str(body.get("cancelType", "") or "项目取消")
                proj["sale"] = ctype; proj["status"] = "alert"; proj["label"] = ctype
                proj["cancelNote"] = reason or ""
                notices.insert(0, {"title": "项目已标记：" + ctype, "text": (proj.get("id") or proj.get("pre")) + " 已标记为「" + ctype + "」" + ("。原因：" + reason if reason else "")})
            elif action == "confirmSuccess":
                pre = proj.get("pre", "") or ""
                if pre.startswith("Y"):
                    newid = pre[1:]  # 预立项转正：去掉 Y 前缀，编号一一对应
                else:
                    seq = int(data.get("seq", 512))
                    newid = datetime.now().strftime("%Y-%m") + "-" + str(seq).zfill(4)
                    data["seq"] = seq + 1
                proj["id"] = newid; proj["sale"] = "成功"; proj["status"] = "delivery"; proj["label"] = "已正式立项"
                pdate = str(proj.get("date", "") or "").strip()
                month = pdate[:7] if (len(pdate) >= 7 and pdate[4] == "-") else datetime.now().strftime("%Y-%m")
                ok, msg = _pull_eos_to_hrpm(proj, month)
                if ok and msg == "already":
                    notices.insert(0, {"title": "销售确认成功", "text": newid + " 已转正式立项（HRPM 中已存在，未重复拉入）。"})
                elif ok:
                    notices.insert(0, {"title": "销售确认成功", "text": newid + " 已转正式立项并自动拉入 HRPM（" + month + "）。"})
                else:
                    notices.insert(0, {"title": "销售确认成功（HRPM 拉入失败）", "text": newid + " 已转正式立项，但自动拉入 HRPM 失败：" + msg})
                notices.insert(0, {"title": "财务通知", "text": "项目 " + newid + "（" + str(proj.get("client", "") or "") + "）已正式立项，请财务登记开票/回款。"})
            else:
                self._send_json({"error": "未知操作"}, 400)
                return
            data["notices"] = notices[:10]
            _save_project_center(data)
            self._send_json({"success": True, "data": data})
            return

        if path == "/api/project-center/update":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400)
                return
            key = body.get("key")
            try:
                key = int(key)
            except Exception:
                key = None
            if key is None:
                self._send_json({"error": "缺少项目 key"}, 400); return
            data = _load_project_center()
            proj = next((p for p in data.get("projects", []) if p.get("_key") == key), None)
            if proj is None:
                self._send_json({"error": "项目不存在"}, 404); return
            # 允许编辑的业务字段；编号/审批状态由系统流转管理，不在此处改
            editable = ["client", "name", "type", "date", "due", "sales", "company",
                        "delivery", "requirements", "brief", "annual"]
            for fld in editable:
                if fld in body:
                    proj[fld] = str(body.get(fld, "") or "")
            if "money" in body:
                proj["money"] = _pc_num(body.get("money"))
            if "income" in body:
                proj["income"] = _pc_num(body.get("income"))
            notices = data.get("notices", [])
            notices.insert(0, {"title": "项目信息已更新", "text": (proj.get("id") or proj.get("pre")) + " 的信息已更新。"})
            data["notices"] = notices[:10]
            _save_project_center(data)
            self._send_json({"success": True, "data": data})
            return

        # ─── EOS 项目拉入 HRPM（正式号关联，单向 EOS→HRPM）───
        if path == "/api/project-center/pull-to-hrpm":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401)
                return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400)
                return
            key = body.get("key")
            month = str(body.get("month", "")).strip() or datetime.now().strftime("%Y-%m")
            try:
                key = int(key)
            except Exception:
                key = None
            if key is None:
                self._send_json({"error": "缺少项目 key"}, 400); return
            pc = _load_project_center()
            proj = next((p for p in pc.get("projects", []) if p.get("_key") == key), None)
            if proj is None:
                self._send_json({"error": "EOS 项目不存在"}, 404); return
            ok, msg = _pull_eos_to_hrpm(proj, month)
            if ok and msg == "already":
                self._send_json({"success": False, "already": True, "error": "该项目已在 HRPM，无需重复拉入"}); return
            if not ok:
                self._send_json({"error": msg}, 400); return
            self._send_json({"success": True, "month": month})
            return

        # ─── EOS 费用报销 v2（多明细报销单 + 审批流 + 审计日志）───
        def _exp_proj_nums():
            pc = _load_project_center()
            s = set()
            for p in pc.get("projects", []):
                for fld in ("id", "pre"):
                    v = str(p.get(fld) or "").strip()
                    if v:
                        s.add(v)
            return s

        def _exp_proj_name(pno):
            if not pno:
                return ""
            pc = _load_project_center()
            for p in pc.get("projects", []):
                if str(p.get("id") or "").strip() == pno or str(p.get("pre") or "").strip() == pno:
                    return str(p.get("name") or p.get("client") or "")
            return ""

        def _exp_find(data, no):
            return next((o for o in data.get("orders", []) if o.get("no") == no), None)

        # 审批流配置（读：admin；写：admin）
        if path == "/api/project-center/expense-flow-config":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            info = self._session_info()
            if info.get("role") != "admin":
                self._send_json({"error": "仅管理员可配置审批流"}, 403); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            cfg = ef.load_config()
            for k in ("departments", "supervisors", "roles", "cc", "project_types",
                      "cost_types", "public_project_no", "user_depts"):
                if k in body:
                    cfg[k] = body[k]
            ef.save_config(cfg)
            self._send_json({"success": True, "config": cfg})
            return

        # 新建报销单（草稿）
        if path == "/api/project-center/expense-order/create":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            cfg = ef.load_config()
            dept = ef.user_dept(me, cfg)
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            data = ef.load_orders()
            seq = int(data.get("seq", 1))
            no = ef.gen_no(datetime.now(), seq)
            maxkey = max([o.get("_key", 0) for o in data.get("orders", [])], default=0)
            details = []
            for d in (body.get("details") or []):
                pno = str(d.get("project_no") or "").strip()
                details.append({
                    "project_no": pno,
                    "project_name": _exp_proj_name(pno),
                    "cost_type": str(d.get("cost_type") or "").strip(),
                    "date": str(d.get("date") or "").strip(),
                    "amount": round(ef._num(d.get("amount")), 2),
                    "note": str(d.get("note") or "").strip(),
                    "attachments": [],
                })
            order = {
                "no": no,
                "_key": maxkey + 1,
                "applicant": me,
                "applicant_dept": dept,
                "dept": dept,
                "project_type": str(body.get("project_type") or "").strip(),
                "link_apply": str(body.get("link_apply") or "").strip(),
                "advance_offset": round(ef._num(body.get("advance_offset")), 2),
                "total": round(sum(x["amount"] for x in details), 2),
                "details": details,
                "status": "draft",
                "node": "",
                "status_label": "草稿",
                "submit_time": "",
                "finish_time": "",
                "timeline": [],
                "audit_log": [],
                "log_tail": "",
                "payment": {},
                "created_at": now,
                "updated_at": now,
            }
            ef.append_log(order, me, "创建草稿", "", "draft")
            data["seq"] = seq + 1
            data.setdefault("orders", []).insert(0, order)
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 保存草稿 / 退回后补充修改
        if path == "/api/project-center/expense-order/update":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能编辑自己的报销单"}, 403); return
            if order.get("status") not in ("draft", "supplement"):
                self._send_json({"error": "当前状态不可编辑"}, 400); return
            old_details = order.get("details") or []
            details = []
            for i, d in enumerate(body.get("details") or []):
                pno = str(d.get("project_no") or "").strip()
                att = []
                if i < len(old_details):
                    att = list(old_details[i].get("attachments") or [])
                details.append({
                    "project_no": pno,
                    "project_name": _exp_proj_name(pno),
                    "cost_type": str(d.get("cost_type") or "").strip(),
                    "date": str(d.get("date") or "").strip(),
                    "amount": round(ef._num(d.get("amount")), 2),
                    "note": str(d.get("note") or "").strip(),
                    "attachments": att,
                })
            order["project_type"] = str(body.get("project_type") or "").strip()
            order["link_apply"] = str(body.get("link_apply") or "").strip()
            order["advance_offset"] = round(ef._num(body.get("advance_offset")), 2)
            order["details"] = details
            order["total"] = round(sum(x["amount"] for x in details), 2)
            ef.append_log(order, me, "编辑", order.get("status"), order.get("status"))
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 提交报销（草稿 / 退回补充 → 待直属上级审批）
        if path == "/api/project-center/expense-order/submit":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能提交自己的报销单"}, 403); return
            if order.get("status") not in ("draft", "supplement"):
                self._send_json({"error": "当前状态不可提交"}, 400); return
            cfg = ef.load_config()
            ok, err = ef.validate_submit(order, cfg, _exp_proj_nums())
            if not ok:
                self._send_json({"error": err}, 400); return
            sup = ef.node_approver("pending_supervisor", order, cfg)
            if not sup:
                self._send_json({"error": "未配置直属上级审批人，请联系管理员在审批流配置中设置"}, 400); return
            roles = cfg.get("roles") or {}
            for rk, label in (("finance_director", "财务总监"), ("general_manager", "总经理"), ("cashier", "出纳")):
                if not str(roles.get(rk) or "").strip():
                    self._send_json({"error": f"未配置{label}，请联系管理员在审批流配置中设置"}, 400); return
            old = order.get("status")
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            order["status"] = "pending_supervisor"
            order["node"] = "pending_supervisor"
            order["submit_time"] = now
            order.setdefault("timeline", []).append({"node": "", "approver": me, "action": "提交", "opinion": "", "time": now})
            ef.append_log(order, me, "提交报销", old, "pending_supervisor")
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 审批通过（当前节点审批人 → 推进到下一节点）
        if path == "/api/project-center/expense-order/approve":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            cfg = ef.load_config()
            node = order.get("node")
            if node not in ef.APPROVAL_ORDER:
                self._send_json({"error": "当前不在审批节点"}, 400); return
            approver = ef.node_approver(node, order, cfg)
            if not approver or approver != me:
                self._send_json({"error": "该节点审批人不是你，无权操作"}, 403); return
            if order.get("applicant") == me:
                self._send_json({"error": "不能审批自己的单据"}, 403); return
            idx = ef.APPROVAL_ORDER.index(node)
            if idx >= len(ef.APPROVAL_ORDER) - 1:
                self._send_json({"error": "打款请走出纳打款节点"}, 400); return
            next_node = ef.APPROVAL_ORDER[idx + 1]
            nxt_approver = ef.node_approver(next_node, order, cfg)
            if not nxt_approver:
                self._send_json({"error": "下一节点审批人未配置，请联系管理员"}, 400); return
            opinion = str(body.get("opinion") or "").strip()
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            order.setdefault("timeline", []).append({"node": ef.NODE_LABEL.get(node, node), "approver": me, "action": "通过", "opinion": opinion, "time": now})
            ef.append_log(order, me, "审批通过", node, next_node, opinion)
            order["node"] = next_node
            order["status"] = next_node
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 退回补充（当前节点审批人，必填原因）
        if path == "/api/project-center/expense-order/return":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            cfg = ef.load_config()
            node = order.get("node")
            if node not in ef.APPROVAL_ORDER:
                self._send_json({"error": "当前不在审批节点"}, 400); return
            approver = ef.node_approver(node, order, cfg)
            if not approver or approver != me:
                self._send_json({"error": "该节点审批人不是你，无权操作"}, 403); return
            if order.get("applicant") == me:
                self._send_json({"error": "不能退回自己的单据"}, 403); return
            reason = str(body.get("reason") or "").strip()
            if not reason:
                self._send_json({"error": "退回原因不能为空"}, 400); return
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            order.setdefault("timeline", []).append({"node": ef.NODE_LABEL.get(node, node), "approver": me, "action": "退回", "opinion": reason, "time": now})
            ef.append_log(order, me, "退回补充", node, "supplement", reason)
            order["status"] = "supplement"
            order["node"] = ""
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 撤回（仅草稿 / 被退回单据，申请人本人）
        if path == "/api/project-center/expense-order/withdraw":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能撤回自己的单据"}, 403); return
            if order.get("status") not in ("draft", "supplement"):
                self._send_json({"error": "仅草稿和被退回的单据可撤回；已进入审批/打款阶段不可撤回"}, 400); return
            old = order.get("status")
            ef.append_log(order, me, "撤回", old, "withdrawn")
            order["status"] = "withdrawn"
            order["node"] = ""
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 出纳打款（仅出纳，需打款日期 + 凭证/流水号）
        if path == "/api/project-center/expense-order/pay":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            cfg = ef.load_config()
            if order.get("status") == "paid":
                self._send_json({"error": "已打款，不能重复打款"}, 400); return
            if order.get("status") != "pending_cashier":
                self._send_json({"error": "当前不在打款阶段"}, 400); return
            cashier = str((cfg.get("roles") or {}).get("cashier") or "").strip()
            if not cashier or cashier != me:
                self._send_json({"error": "只有出纳可以执行打款"}, 403); return
            if order.get("applicant") == me:
                self._send_json({"error": "出纳不能给自己打款"}, 403); return
            pay_date = str(body.get("pay_date") or "").strip()
            voucher = str(body.get("voucher") or "").strip()
            if not pay_date:
                self._send_json({"error": "请填写打款日期"}, 400); return
            if not voucher:
                self._send_json({"error": "请填写打款凭证/流水号"}, 400); return
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            order["payment"] = {"date": pay_date, "voucher": voucher, "by": me, "time": now}
            order.setdefault("timeline", []).append({"node": "出纳", "approver": me, "action": "打款", "opinion": "凭证/流水号：" + voucher, "time": now})
            ef.append_log(order, me, "出纳打款", "pending_cashier", "paid", voucher)
            order["status"] = "paid"
            order["node"] = ""
            order["finish_time"] = now
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 上传附件（multipart：order_no, detail_idx, file）
        if path == "/api/project-center/expense-upload":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            fields, files = self._read_multipart()
            if not files:
                self._send_json({"error": "未收到文件"}, 400); return
            no = str(fields.get("order_no") or "").strip()
            try:
                detail_idx = int(fields.get("detail_idx", "0"))
            except Exception:
                detail_idx = -1
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能给自己的单据上传附件"}, 403); return
            if order.get("status") not in ("draft", "supplement"):
                self._send_json({"error": "仅草稿/补充阶段可上传附件"}, 400); return
            cfg = ef.load_config()
            saved = []
            for f in files:
                fn = str(f.get("filename") or "")
                data_bytes = f.get("data") or b""
                ok, err = ef.allowed_attach(fn, len(data_bytes), cfg)
                if not ok:
                    self._send_json({"error": err}, 400); return
                rec, err2 = ef.store_attachment(order, detail_idx, fn, data_bytes, me)
                if rec is None:
                    self._send_json({"error": err2}, 400); return
                saved.append(rec)
            ef.append_log(order, me, "上传附件", order.get("status"), order.get("status"), f"{len(saved)} 份")
            ef.save_orders(data)
            self._send_json({"success": True, "attachments": saved, "order": order})
            return

        # 删除附件（申请人本人，草稿/补充阶段）
        if path == "/api/project-center/expense-attachment-delete":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            fid = str(body.get("file") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能删除自己单据的附件"}, 403); return
            if order.get("status") not in ("draft", "supplement"):
                self._send_json({"error": "仅草稿/补充阶段可删除附件"}, 400); return
            removed = None
            for d in order.get("details") or []:
                atts = d.get("attachments") or []
                for a in atts:
                    if a.get("id") == fid:
                        removed = a
                        break
                if removed:
                    atts.remove(removed)
                    break
            if removed is None:
                self._send_json({"error": "附件不存在"}, 404); return
            abs_path = os.path.join(ef.ATTACH_DIR, removed.get("path", ""))
            try:
                if os.path.exists(abs_path):
                    os.remove(abs_path)
            except Exception:
                pass
            ef.append_log(order, me, "删除附件", order.get("status"), order.get("status"), removed.get("name", ""))
            ef.save_orders(data)
            self._send_json({"success": True, "order": order})
            return

        # 删除草稿（申请人本人，仅草稿可彻底删除）
        if path == "/api/project-center/expense-order/delete":
            if not self._check_eos_auth():
                self._send_json({"error": "需要登录"}, 401); return
            try:
                body = self._read_body()
            except Exception as e:
                self._send_json({"error": f"Invalid body: {e}"}, 400); return
            info = self._session_info()
            me = info.get("name", "")
            role = info.get("role", "viewer")
            no = str(body.get("no") or "").strip()
            data = ef.load_orders()
            order = _exp_find(data, no)
            if order is None:
                self._send_json({"error": "报销单不存在"}, 404); return
            if order.get("applicant") != me and role != "admin":
                self._send_json({"error": "只能删除自己的单据"}, 403); return
            if order.get("status") != "draft":
                self._send_json({"error": "仅草稿可彻底删除，已提交单据请走撤回流程"}, 400); return
            data["orders"] = [o for o in data.get("orders", []) if o.get("no") != no]
            ef.save_orders(data)
            self._send_json({"success": True})
            return

        # ─── 视频部排期保存/导入（独立登录，复用CRM端口）───
        if path.startswith("/api/video-schedule/"):
            if not self._check_video_auth():
                self._require_video_auth(api=True)
                return
            if not self._can_access_video():
                self._send_json({"error": "仅已关联排期的内部员工及管理员可访问HRPM"}, 403)
                return

        if path == "/api/video-schedule/task-feedback":
            info = self._session_info() or {}
            actor = info.get("name")
            if info.get("role") not in ("admin", "viewer") or not actor:
                self._send_json({"error": "仅内部员工可提交反馈"}, 403); return
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                self._send_json({"error": "需要JSON请求"}, 415); return
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host", ""):
                self._send_json({"error": "禁止跨站反馈"}, 403); return
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 4096:
                    self._send_json({"error": "请求长度无效"}, 400); return
                body = self._read_body()
                tid, rev = body.get("task_id"), body.get("revision")
                if not isinstance(tid, str) or not tid.startswith("task_") or type(rev) is not int or rev < 1:
                    self._send_json({"error": "任务标识或版本无效"}, 400); return
                data = load_video_data_file()
                args = (tid, rev, actor, info.get("role") == "admin", body.get("action"), body.get("note", ""))
                save_video_data_file(data, task_feedback=args)
                task = next(t for t in hrpm_tasks.public_tasks(data) if t["task_id"] == tid)
                self._send_json({"success": True, "task": task})
            except PermissionError as e:
                self._send_json({"error": str(e)}, 403)
            except hrpm_tasks.TaskConflict as e:
                self._send_json({"error": str(e)}, 409)
            except (ValueError, TypeError, AttributeError):
                self._send_json({"error": "反馈格式无效或缺少异常说明"}, 400)
            return

        if path == "/api/video-schedule/task-confirm":
            info = self._session_info() or {}
            employee = info.get("name")
            if info.get("role") not in ("admin", "viewer") or not employee:
                self._send_json({"error": "仅内部员工可确认本人任务"}, 403); return
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                self._send_json({"error": "需要JSON请求"}, 415); return
            # Reject cross-origin browser submissions; allow authenticated same-host clients.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host", ""):
                self._send_json({"error": "禁止跨站确认"}, 403); return
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 4096:
                    self._send_json({"error": "请求长度无效"}, 400); return
                body = self._read_body()
                tid, revision = body.get("task_id"), body.get("revision")
                if not isinstance(tid, str) or not tid.startswith("task_") or type(revision) is not int or revision < 1:
                    self._send_json({"error": "任务标识或版本无效"}, 400); return
                data = load_video_data_file()
                prior = next((t for t in hrpm_tasks.public_tasks(data, employee) if t["task_id"] == tid), None)
                stamp = hrpm_tasks.confirm_task(data, tid, revision, employee)
                if not prior or not prior["confirmed_at"]:
                    save_video_data_file(data, task_ack=(tid, revision, employee))
                    stamp = next(t["confirmed_at"] for t in hrpm_tasks.public_tasks(data, employee) if t["task_id"] == tid)
                self._send_json({"success": True, "task_id": tid, "revision": revision, "confirmed_at": stamp})
            except PermissionError as e:
                self._send_json({"error": str(e)}, 403)
            except hrpm_tasks.TaskConflict as e:
                self._send_json({"error": str(e)}, 409)
            except (ValueError, TypeError, AttributeError):
                self._send_json({"error": "请求格式无效"}, 400)
            return

        if path.startswith("/api/video-schedule/") and not self._is_admin():
            self._send_json({"error": "仅管理员可修改视频部排期"}, 403); return

        # ─── 通话纪要（多次上传文字 → AI 总结 → 按上传时间标日期）───
        if path == "/api/video-schedule/communication-add":
            try:
                import random
                body = self._read_body()
                name = str(body.get("name", "")).strip()
                source_text = str(body.get("source_text", "")).strip()
                month = str(body.get("month", "")).strip()
                row = str(body.get("row", "")).strip()
                if not name:
                    self._send_json({"error": "缺少项目名称"}, 400); return
                if not source_text:
                    self._send_json({"error": "通话记录内容不能为空"}, 400); return
                cdata = _load_communications()
                now = datetime.now()
                summary, err = _ai_summarize_communication(source_text)
                comm = {
                    "id": "comm_" + secrets.token_hex(16),
                    "project_name": name,
                    "month": month,
                    "row": row,
                    "source_text": source_text,
                    "summary": summary or "",
                    "summary_status": "ok" if summary else "failed",
                    "summary_error": err or "",
                    "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
                    "created_date": now.strftime("%Y-%m-%d"),
                }
                cdata.setdefault("communications", []).append(comm)
                cdata["seq"] = int(cdata.get("seq", 1)) + 1
                _save_communications(cdata)
                self._send_json({"success": True, "communication": comm})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/communication-delete":
            try:
                body = self._read_body()
                cid = str(body.get("id", "")).strip()
                if not cid:
                    self._send_json({"error": "缺少记录ID"}, 400); return
                cdata = _load_communications()
                items = cdata.get("communications", [])
                before = len(items)
                cdata["communications"] = [c for c in items if c.get("id") != cid]
                if len(cdata["communications"]) == before:
                    self._send_json({"error": "纪要记录不存在"}, 404); return
                _save_communications(cdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        # ─── 视频部排期成本统计（costs）───
        if path == "/api/video-schedule/cost-add":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0))
                date = str(body.get("date", "")).strip()
                category = str(body.get("category", "")).strip()
                subcategory = str(body.get("subcategory", "")).strip()
                import math
                try:
                    amount = float(body.get("amount", 0))
                    if not math.isfinite(amount): raise ValueError()
                except (TypeError, ValueError, OverflowError):
                    self._send_json({"error": "金额必须为有效数字"}, 400); return
                note = str(body.get("note", "")).strip()
                if not month or not row or not category:
                    self._send_json({"error": "缺少必要参数"}, 400); return
                if not os.path.exists(VIDEO_DATA_FILE):
                    self._send_json({"error": "暂无视频部排期数据"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0)) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                costs = proj.setdefault("costs", [])
                import random
                cost_id = "cost_" + secrets.token_hex(16)
                cost_entry = {
                    "id": cost_id,
                    "date": date,
                    "category": category,
                    "subcategory": subcategory,
                    "amount": amount,
                    "note": note
                }
                costs.append(cost_entry)
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "cost": cost_entry})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/cost-update":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0))
                cost_id = str(body.get("cost_id", "")).strip()
                date = str(body.get("date", "")).strip()
                category = str(body.get("category", "")).strip()
                subcategory = str(body.get("subcategory", "")).strip()
                import math
                try:
                    amount = float(body.get("amount", 0))
                    if not math.isfinite(amount): raise ValueError()
                except (TypeError, ValueError, OverflowError):
                    self._send_json({"error": "金额必须为有效数字"}, 400); return
                note = str(body.get("note", "")).strip()
                if not month or not row or not cost_id:
                    self._send_json({"error": "缺少必要参数"}, 400); return
                if not os.path.exists(VIDEO_DATA_FILE):
                    self._send_json({"error": "暂无视频部排期数据"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0)) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                costs = proj.setdefault("costs", [])
                cost_entry = next((c for c in costs if c.get("id") == cost_id), None)
                if not cost_entry:
                    self._send_json({"error": "成本记录不存在"}, 404); return
                if cost_entry.get("source") == "排期自动" and date and date != cost_entry.get("date"):
                    self._send_json({"error": "自动成本日期须通过排期调整；请先处理锁定成本"}, 409); return
                if date:
                    cost_entry["date"] = date
                if category:
                    cost_entry["category"] = category
                cost_entry["subcategory"] = subcategory
                cost_entry["amount"] = amount
                cost_entry["note"] = note
                cost_entry["locked"] = True  # 手动修改后锁定，防止排期同步覆盖
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/cost-delete":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0))
                cost_id = str(body.get("cost_id", "")).strip()
                if not month or not row or not cost_id:
                    self._send_json({"error": "缺少必要参数"}, 400); return
                if not os.path.exists(VIDEO_DATA_FILE):
                    self._send_json({"error": "暂无视频部排期数据"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0)) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                costs = proj.setdefault("costs", [])
                before = len(costs)
                proj["costs"] = [c for c in costs if c.get("id") != cost_id]
                if len(proj["costs"]) == before:
                    self._send_json({"error": "成本记录不存在"}, 404); return
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/project-update":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0))
                field = str(body.get("field", "")).strip()
                value = body.get("value", "")
                if field not in ("name", "project_no", "type", "owner", "stage", "priority", "manual_note", "first_date", "last_date", "amount", "arranged", "received", "arranged_shoot", "arranged_post", "received_shoot", "received_post", "scope"):
                    self._send_json({"error": "字段不允许修改"}, 400); return
                if not os.path.exists(VIDEO_DATA_FILE):
                    self._send_json({"error": "暂无视频部排期数据"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0)) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                if field in ("arranged", "received", "arranged_shoot", "arranged_post", "received_shoot", "received_post"):
                    proj[field] = bool(value)
                else:
                    proj[field] = str(value).strip() if value is not None else ""
                if field in ("first_date", "last_date", "stage", "amount"):
                    _sync_video_project_dates(proj)
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path in ("/api/video-schedule/project-add", "/api/video-schedule/project-save"):
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                if not month:
                    self._send_json({"error": "缺少月份"}, 400); return
                if not os.path.exists(VIDEO_DATA_FILE):
                    self._send_json({"error": "暂无视频部排期数据"}, 400); return
                vdata = load_video_data_file()
                months = vdata.setdefault("months", {})
                mdata = months.setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
                projects = mdata.setdefault("projects", [])
                now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                def clean_timeline(items):
                    # 编辑表单(openProjectForm→submitProjectForm)只回传 date+content，
                    # 若整表重建会把 staff/start/end/kind/link_id 全抹掉（Bug：改进度→排期关联员工消失）。
                    # 按 link_id（优先）或 (date, content) 匹配旧节点，把关联员工字段带回来。
                    existing = proj.get("timeline") or []
                    by_link = {}
                    for t in existing:
                        lid = str(t.get("link_id", "") or "").strip()
                        if lid:
                            by_link.setdefault(lid, []).append(t)
                    consumed = set()
                    out = []
                    for it in items or []:
                        d = str(it.get("date", "")).strip()
                        c = str(it.get("content", "")).strip()
                        if not (d or c):
                            continue
                        node = {"date": d, "content": c}
                        src = None
                        lid = str(it.get("link_id", "") or "").strip()
                        if lid:
                            for cand in by_link.get(lid, []):
                                if id(cand) not in consumed:
                                    src = cand
                                    consumed.add(id(src))
                                    break
                        if src is None:
                            for cand in existing:
                                if id(cand) in consumed:
                                    continue
                                if (str(cand.get("date", "")).strip(),
                                        str(cand.get("content", "")).strip()) == (d, c):
                                    src = cand
                                    consumed.add(id(src))
                                    break
                        if src is not None:
                            for _k in ("staff", "start", "end", "kind", "link_id"):
                                _v = src.get(_k)
                                if _v not in (None, ""):
                                    node[_k] = _v
                        out.append(node)
                    out.sort(key=lambda x: x.get("date") or "9999-99-99")
                    return out
                if path.endswith("project-add"):
                    next_row = max([int(p.get("row", 0) or 0) for p in projects] + [7]) + 1
                    proj = {"row": next_row, "created_at": now_ts, "project_uid": "project_" + secrets.token_hex(16)}
                    projects.append(proj)
                else:
                    row = int(body.get("row", 0) or 0)
                    proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                    if not proj:
                        self._send_json({"error": "项目不存在"}, 404); return
                for k in ("name", "project_no", "type", "owner", "stage", "priority", "manual_note", "first_date", "last_date", "amount", "scope"):
                    if k in body:
                        proj[k] = str(body.get(k) or "").strip()
                proj.setdefault("stage", "未排期")
                proj.setdefault("priority", "普通")
                if "timeline" in body or path.endswith("project-add"):
                    proposed_timeline = clean_timeline(body.get("timeline", []))
                    old_links = {t.get("link_id") for t in proj.get("timeline", []) if t.get("link_id")}
                    new_links = {t.get("link_id") for t in proposed_timeline if t.get("link_id")}
                    if old_links - new_links:
                        self._send_json({"error": "存在关联人员排期，请在排期编辑中解除关联后再保存"}, 409); return
                    old_nodes = {t.get("link_id"): (t.get("date"), t.get("content")) for t in proj.get("timeline", []) if t.get("link_id")}
                    new_nodes = {t.get("link_id"): (t.get("date"), t.get("content")) for t in proposed_timeline if t.get("link_id")}
                    if old_nodes != new_nodes or len(new_links) != sum(bool(t.get("link_id")) for t in proposed_timeline):
                        self._send_json({"error": "关联节点日期或内容请在排期编辑中修改"}, 409); return
                    proj["timeline"] = proposed_timeline
                _sync_video_project_dates(proj)
                proj["updated_at"] = now_ts
                # 补齐本月日期，确保甘特图从1号到月末最后一天
                try:
                    y, mo = [int(x) for x in month.split("-")]
                    import calendar as _cal
                    month_dates = [date(y, mo, d).isoformat() for d in range(1, _cal.monthrange(y, mo)[1] + 1)]
                    existing = set(mdata.get("dates", []))
                    mdata["dates"] = sorted(existing.union(month_dates))
                except Exception:
                    pass
                save_video_data_file(vdata)
                self._send_json({"success": True, "project": proj})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/project-copy":
            try:
                body = self._read_body()
                from_month = str(body.get("fromMonth", "")).strip()
                to_month = str(body.get("toMonth", "")).strip()
                row = int(body.get("row", 0) or 0)
                if not row or from_month == to_month or not all(_valid_video_month_day(m, m + "-01") for m in (from_month, to_month)):
                    self._send_json({"error": "请选择两个不同的有效月份及项目行号"}, 400); return
                vdata = load_video_data_file()
                months = vdata.setdefault("months", {})
                from_data = months.get(from_month, {})
                from_projects = from_data.get("projects", [])
                proj = next((p for p in from_projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "源项目不存在"}, 404); return
                # 创建目标月份数据
                to_data = months.setdefault(to_month, {"month": to_month, "dates": [], "projects": [], "staff": []})
                to_projects = to_data.setdefault("projects", [])
                try:
                    existing = _video_copy_target(proj, to_projects)
                except _VideoSyncConflict as e:
                    self._send_json({"error": str(e)}, 409); return
                if existing is not None:
                    self._send_json({"success": True, "project": existing, "toMonth": to_month, "already_exists": True}); return
                # 计算新项目行号，避免冲突
                existing_rows = {int(p.get("row", 0) or 0) for p in to_projects}
                next_row = max(existing_rows or [7]) + 1
                # 只复制基本信息，清空 timeline（排期内容不复制）
                new_proj = {
                    "row": next_row,
                    "project_uid": proj["project_uid"],
                    "name": proj.get("name", ""),
                    "project_no": proj.get("project_no", ""),
                    "type": proj.get("type", ""),
                    "owner": proj.get("owner", ""),
                    "stage": proj.get("stage", "未排期"),
                    "priority": proj.get("priority", "普通"),
                    "amount": proj.get("amount", ""),
                    "timeline": [],
                    "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                to_projects.append(new_proj)
                # 补齐目标月份日期
                try:
                    y, mo = [int(x) for x in to_month.split("-")]
                    import calendar as _cal
                    month_dates = [date(y, mo, d).isoformat() for d in range(1, _cal.monthrange(y, mo)[1] + 1)]
                    existing = set(to_data.get("dates", []))
                    to_data["dates"] = sorted(existing.union(month_dates))
                except Exception:
                    pass
                save_video_data_file(vdata)
                self._send_json({"success": True, "project": new_proj, "toMonth": to_month})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/project-delete":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                if not month or not row:
                    self._send_json({"error": "缺少月份或项目行号"}, 400); return
                vdata = load_video_data_file()
                mdata = vdata.get("months", {}).get(month, {})
                projects = mdata.get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                # Do not orphan schedules, costs or communications by deleting their project.
                if (proj.get("costs") or any(
                        str(a.get("project_row") or "") == str(row)
                        for person in mdata.get("staff", [])
                        for a in person.get("assignments", []))):
                    self._send_json({"error": "项目仍有关联人员排期或成本，请先解除关联"}, 409); return
                if any(str(c.get("month") or "") == month and str(c.get("row") or "") == str(row)
                       for c in _load_communications().get("communications", [])):
                    self._send_json({"error": "项目仍有关联通话纪要，请先处理纪要"}, 409); return
                projects.remove(proj)
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/project-day-save":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                day = str(body.get("date", "")).strip()
                content = str(body.get("content", "")).strip()
                staff_blocks = body.get("staff_blocks", []) or []
                if not row or not _valid_video_month_day(month, day):
                    self._send_json({"error": "缺少项目行号或日期不属于所选月份"}, 400); return
                vdata = load_video_data_file()
                _ensure_video_defaults(vdata)
                mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
                projects = mdata.setdefault("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                staff = mdata.setdefault("staff", [])
                _video_validate_link_input(vdata, month, day, staff_blocks, row=row)
                # 1. 记录旧关联 link_id（用于删除不再安排的人员排期）
                old_link_ids = {t.get("link_id") for t in (proj.get("timeline") or []) if str(t.get("date", "")).strip() == day and t.get("link_id")}
                # 2. 重建项目当天时间线：纯文本节点 + 关联员工节点
                proj["timeline"] = [t for t in (proj.get("timeline") or []) if str(t.get("date", "")).strip() != day]
                for line in [x.strip() for x in content.replace("；", "\n").replace(";", "\n").splitlines() if x.strip()]:
                    proj["timeline"].append({"date": day, "content": line})
                new_link_ids = set()
                lid_owner = {}
                for b in staff_blocks:
                    nm = str(b.get("name", "")).strip()
                    if not nm:
                        continue
                    person = next((s for s in staff if s.get("name") == nm), None)
                    if not person:
                        person = {"name": nm, "assignments": []}
                        staff.append(person)
                        _ensure_video_staff_profile(vdata, nm, "兼职" if "兼职" in nm else "全职")
                    start = str(b.get("start", "")).strip()
                    end = str(b.get("end", "")).strip()
                    kind = _video_task_category(str(b.get("content", "")), str(b.get("kind", "")).strip() or "拍摄")
                    bcontent = str(b.get("content", "")).strip()
                    # 防御性剥离「项目名｜」前缀（历史残留，避免项目弹窗里地点/任务与项目名重复）；剥后为空则保留原文
                    pnm = str(proj.get("name", "")).strip()
                    if pnm and (bcontent == pnm or bcontent.startswith(pnm + "｜") or bcontent.startswith(pnm + "|")):
                        _nc2 = bcontent[len(pnm):].lstrip("｜|:： \t")
                        if _nc2:
                            bcontent = _nc2
                    lid = str(b.get("link_id", "") or "").strip() or _new_link_id()
                    new_link_ids.add(lid)
                    lid_owner[lid] = nm
                    _upsert_staff_assignment(person, day, lid, start, end, kind, bcontent, row, proj.get("name", ""))
                    _upsert_project_timeline_node(proj, day, lid, nm, start, end, kind, bcontent)
                    _recompute_video_staff_member(person)
                # 3. 全量对账：当天该项目的人员排期必须与新保存的员工名单完全一致
                #    ① 名单外的人（含无 link_id 老记录）→ 删除
                #    ② link_id 归属变更（下拉框 A→B 复用同一 link_id）→ 旧持有者删除
                new_names = {str(b.get("name", "")).strip() for b in staff_blocks if str(b.get("name", "")).strip()}
                affected = set()
                for s in staff:
                    before = len(s.get("assignments", []))
                    kept = []
                    for a in s.get("assignments", []):
                        pr = a.get("project_row", "")
                        if isinstance(pr, float) and pr.is_integer():
                            pr = int(pr)
                        same_day_proj = (a.get("date") == day and str(pr or "") == str(row) and a.get("subtask_id") is None)
                        lid = a.get("link_id")
                        if same_day_proj and (not lid or lid not in new_link_ids):
                            continue  # 人已不在当天安排里（含无 link_id 老记录）
                        if lid and lid in lid_owner and lid_owner[lid] != s.get("name"):
                            continue  # link_id 已归属他人（下拉框换人残留）
                        kept.append(a)
                    s["assignments"] = kept
                    if len(s.get("assignments", [])) != before:
                        _recompute_video_staff_member(s)
                        affected.add(s.get("name"))
                for b in staff_blocks:
                    nm = str(b.get("name", "")).strip()
                    if nm:
                        affected.add(nm)
                if day not in mdata.setdefault("dates", []):
                    mdata["dates"].append(day); mdata["dates"] = sorted(mdata["dates"])
                # 4. 成本同步：按受影响员工当天完整排期重建
                for nm in affected:
                    person = next((s for s in staff if s.get("name") == nm), None)
                    if person:
                        _auto_sync_staff_costs(vdata, month, day, nm, [a for a in person.get("assignments", []) if a.get("date") == day])
                _sync_video_project_dates(proj)
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "project": proj})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path in ("/api/video-schedule/timeline-day-save", "/api/video-schedule/timeline-day-move"):
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                if not month or not row:
                    self._send_json({"error": "缺少月份或项目行号"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                timeline = list(proj.get("timeline") or [])
                if path.endswith("timeline-day-save"):
                    day = str(body.get("date", "")).strip()
                    content = str(body.get("content", "")).strip()
                    if not _valid_video_month_day(month, day):
                        self._send_json({"error": "日期必须属于所选月份"}, 400); return
                    timeline = [t for t in timeline if str(t.get("date", "")).strip() != day or t.get("staff") or t.get("link_id")]
                    for line in [x.strip() for x in content.replace("；", "\n").replace(";", "\n").splitlines() if x.strip()]:
                        timeline.append({"date": day, "content": line})
                else:
                    old_day = str(body.get("old_date", "")).strip()
                    new_day = str(body.get("new_date", "")).strip()
                    if not (_valid_video_month_day(month, old_day) and _valid_video_month_day(month, new_day)) or old_day == new_day:
                        self._send_json({"error": "请选择同月内两个不同日期"}, 400); return
                    _video_validate_timeline_move(vdata["months"][month], row, timeline, old_day)
                    moved = False
                    staff_moves = []
                    for t in timeline:
                        if str(t.get("date", "")).strip() == old_day:
                            t["date"] = new_day
                            moved = True
                            if t.get("link_id") and t.get("staff"):
                                staff_moves.append((t.get("staff"), t.get("link_id")))
                    if not moved:
                        self._send_json({"error": "原日期没有节点"}, 400); return
                    # 双向联动：同步移动关联的人员排期
                    if staff_moves:
                        mdata = vdata.get("months", {}).get(month, {})
                        for s in mdata.get("staff", []):
                            lids = {lid for (nm, lid) in staff_moves if nm == s.get("name")}
                            if not lids:
                                continue
                            changed = False
                            for a in s.get("assignments", []):
                                if a.get("link_id") in lids and a.get("date") == old_day:
                                    a["date"] = new_day
                                    changed = True
                            if changed:
                                _recompute_video_staff_member(s)
                                _auto_sync_staff_costs(vdata, month, old_day, s.get("name"), [a for a in s.get("assignments", []) if a.get("date") == old_day])
                                _auto_sync_staff_costs(vdata, month, new_day, s.get("name"), [a for a in s.get("assignments", []) if a.get("date") == new_day])
                proj["timeline"] = timeline
                _sync_video_project_dates(proj)
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "project": proj})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        # ─── 子任务 API ───
        if path == "/api/video-schedule/subtask-add":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                name = str(body.get("name", "新子任务")).strip()
                if not month or not row:
                    self._send_json({"error": "缺少月份或项目行号"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.setdefault("subtasks", [])
                idx = len(subtasks)
                subtasks.append({"name": name, "timeline": [], "id": _new_link_id()})
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "subtask_index": idx, "subtask": subtasks[idx]})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/subtask-update":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                idx = int(body.get("subtask_index", -1))
                name = str(body.get("name", "")).strip()
                if not month or not row or idx < 0:
                    self._send_json({"error": "缺少参数"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.get("subtasks", [])
                if idx >= len(subtasks):
                    self._send_json({"error": "子任务不存在"}, 404); return
                if name:
                    subtasks[idx]["name"] = name
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "subtask": subtasks[idx]})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/subtask-delete":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                idx = int(body.get("subtask_index", -1))
                if not month or not row or idx < 0:
                    self._send_json({"error": "缺少参数"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.get("subtasks", [])
                if idx >= len(subtasks):
                    self._send_json({"error": "子任务不存在"}, 404); return
                deleted_id = subtasks[idx].get("id")
                if deleted_id is None and any(t.get("staff") or t.get("link_id") for t in subtasks[idx].get("timeline", [])):
                    raise _VideoSyncConflict("子任务关联缺少稳定 ID，请先核对")
                subtasks.pop(idx)
                # 删除该子任务关联的人员排期（按稳定 id，避免索引错位）
                if deleted_id is not None:
                    mdata_del = vdata.get("months", {}).get(month, {})
                    for s in mdata_del.get("staff", []):
                        assignments = s.get("assignments", [])
                        removed = [a for a in assignments if str(a.get("project_row")) == str(row) and a.get("subtask_id") == deleted_id]
                        if removed:
                            s["assignments"] = [a for a in assignments if a not in removed]
                            _recompute_video_staff_member(s)
                            for day in {a.get("date") for a in removed if a.get("date")}:
                                _auto_sync_staff_costs(vdata, month, day, s.get("name"), [a for a in s["assignments"] if a.get("date") == day])
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/subtask-day-save":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                idx = int(body.get("subtask_index", -1))
                day = str(body.get("date", "")).strip()
                content = str(body.get("content", "")).strip()
                staff_blocks = body.get("staff_blocks", []) or []
                if not row or idx < 0 or not _valid_video_month_day(month, day):
                    self._send_json({"error": "缺少参数或日期不属于所选月份"}, 400); return
                vdata = load_video_data_file()
                _ensure_video_defaults(vdata)
                mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
                projects = mdata.setdefault("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.setdefault("subtasks", [])
                if idx >= len(subtasks):
                    self._send_json({"error": "子任务不存在"}, 404); return
                st = subtasks[idx]
                st_id = st.get("id") if st.get("id") is not None else _new_link_id()
                st["id"] = st_id
                stname = str(st.get("name", "") or "").strip()
                staff = mdata.setdefault("staff", [])
                _video_validate_link_input(vdata, month, day, staff_blocks, row=row, subtask_id=st_id)
                # 1. 重建子任务当天 timeline：纯文本 + 关联员工节点
                st["timeline"] = [t for t in (st.get("timeline") or []) if str(t.get("date", "")).strip() != day]
                for line in [x.strip() for x in content.replace("；", "\n").replace(";", "\n").splitlines() if x.strip()]:
                    st["timeline"].append({"date": day, "content": line})
                new_link_ids = set()
                lid_owner = {}
                for b in staff_blocks:
                    nm = str(b.get("name", "")).strip()
                    if not nm:
                        continue
                    person = next((s for s in staff if s.get("name") == nm), None)
                    if not person:
                        person = {"name": nm, "assignments": []}
                        staff.append(person)
                        _ensure_video_staff_profile(vdata, nm, "兼职" if "兼职" in nm else "全职")
                    start = str(b.get("start", "")).strip()
                    end = str(b.get("end", "")).strip()
                    kind = _video_task_category(str(b.get("content", "")), str(b.get("kind", "")).strip() or "拍摄")
                    bcontent = str(b.get("content", "")).strip()
                    lid = str(b.get("link_id", "") or "").strip() or _new_link_id()
                    new_link_ids.add(lid)
                    lid_owner[lid] = nm
                    _upsert_staff_assignment(person, day, lid, start, end, kind, bcontent, row, proj.get("name", ""), st_id, stname)
                    st["timeline"].append({"date": day, "content": bcontent, "staff": nm,
                                           "start": start, "end": end, "kind": kind, "link_id": lid})
                    _recompute_video_staff_member(person)
                # 2. 子任务范围对账：当天该子任务的人员排期与新员工名单完全一致
                new_names = {str(b.get("name", "")).strip() for b in staff_blocks if str(b.get("name", "")).strip()}
                affected = set()
                for s in staff:
                    before = len(s.get("assignments", []))
                    kept = []
                    for a in s.get("assignments", []):
                        pr = a.get("project_row", "")
                        if isinstance(pr, float) and pr.is_integer():
                            pr = int(pr)
                        same_subtask = (a.get("date") == day and str(pr or "") == str(row) and a.get("subtask_id") == st_id)
                        lid = a.get("link_id")
                        if same_subtask and (not lid or lid not in new_link_ids):
                            continue
                        if lid and lid in lid_owner and lid_owner[lid] != s.get("name"):
                            continue
                        kept.append(a)
                    s["assignments"] = kept
                    if len(s.get("assignments", [])) != before:
                        _recompute_video_staff_member(s)
                        affected.add(s.get("name"))
                for b in staff_blocks:
                    nm = str(b.get("name", "")).strip()
                    if nm:
                        affected.add(nm)
                if day not in mdata.setdefault("dates", []):
                    mdata["dates"].append(day); mdata["dates"] = sorted(mdata["dates"])
                # 3. 成本同步：按受影响员工当天完整排期重建
                for nm in affected:
                    person = next((s for s in staff if s.get("name") == nm), None)
                    if person:
                        _auto_sync_staff_costs(vdata, month, day, nm, [a for a in person.get("assignments", []) if a.get("date") == day])
                _sync_video_project_dates(proj)
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "subtask": st})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/subtask-timeline-save":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                idx = int(body.get("subtask_index", -1))
                day = str(body.get("date", "")).strip()
                content = str(body.get("content", "")).strip()
                if not month or not row or idx < 0 or not _valid_video_month_day(month, day):
                    self._send_json({"error": "缺少参数"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.get("subtasks", [])
                if idx >= len(subtasks):
                    self._send_json({"error": "子任务不存在"}, 404); return
                timeline = list(subtasks[idx].get("timeline") or [])
                timeline = [t for t in timeline if str(t.get("date", "")).strip() != day or t.get("staff") or t.get("link_id")]
                for line in [x.strip() for x in content.replace("；", "\n").replace(";", "\n").splitlines() if x.strip()]:
                    timeline.append({"date": day, "content": line})
                subtasks[idx]["timeline"] = timeline
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "subtask": subtasks[idx]})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/subtask-timeline-move":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                row = int(body.get("row", 0) or 0)
                idx = int(body.get("subtask_index", -1))
                old_day = str(body.get("old_date", "")).strip()
                new_day = str(body.get("new_date", "")).strip()
                if not month or not row or idx < 0 or not (_valid_video_month_day(month, old_day) and _valid_video_month_day(month, new_day)) or old_day == new_day:
                    self._send_json({"error": "缺少参数"}, 400); return
                vdata = load_video_data_file()
                projects = vdata.get("months", {}).get(month, {}).get("projects", [])
                proj = next((p for p in projects if int(p.get("row", 0) or 0) == row), None)
                if not proj:
                    self._send_json({"error": "项目不存在"}, 404); return
                subtasks = proj.get("subtasks", [])
                if idx >= len(subtasks):
                    self._send_json({"error": "子任务不存在"}, 404); return
                timeline = list(subtasks[idx].get("timeline") or [])
                if any(t.get("date") == old_day and (t.get("staff") or t.get("link_id")) for t in timeline) and subtasks[idx].get("id") is None:
                    raise _VideoSyncConflict("子任务缺少稳定 ID，请先核对")
                _video_validate_timeline_move(vdata["months"][month], row, timeline, old_day, subtasks[idx].get("id"))
                moved = False
                staff_moves = []
                for t in timeline:
                    if str(t.get("date", "")).strip() == old_day:
                        t["date"] = new_day
                        moved = True
                        if t.get("link_id") and t.get("staff"):
                            staff_moves.append((t.get("staff"), t.get("link_id")))
                if not moved:
                    self._send_json({"error": "原日期没有节点"}, 400); return
                subtasks[idx]["timeline"] = timeline
                # 双向联动：同步移动关联的人员排期 + 成本
                if staff_moves:
                    mdata_move = vdata.get("months", {}).get(month, {})
                    for s in mdata_move.get("staff", []):
                        lids = {lid for (nm, lid) in staff_moves if nm == s.get("name")}
                        if not lids:
                            continue
                        changed = False
                        for a in s.get("assignments", []):
                            if a.get("link_id") in lids and a.get("date") == old_day:
                                a["date"] = new_day
                                changed = True
                        if changed:
                            _recompute_video_staff_member(s)
                            _auto_sync_staff_costs(vdata, month, old_day, s.get("name"), [a for a in s.get("assignments", []) if a.get("date") == old_day])
                            _auto_sync_staff_costs(vdata, month, new_day, s.get("name"), [a for a in s.get("assignments", []) if a.get("date") == new_day])
                proj["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_video_data_file(vdata)
                self._send_json({"success": True, "subtask": subtasks[idx]})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return


        if path == "/api/video-schedule/staff-profile-save":
            try:
                body = self._read_body()
                old_name = str(body.get("old_name", "")).strip()
                new_name = str(body.get("new_name", "")).strip()
                if not new_name:
                    self._send_json({"error": "缺少人员姓名"}, 400); return
                vdata = load_video_data_file()
                _ensure_video_defaults(vdata)
                
                # 如果名字变了，需要更新所有月份的数据
                if old_name and old_name != new_name:
                    # 检查新名字是否已存在
                    if new_name in vdata.get("staff_profiles", {}):
                        self._send_json({"error": "该姓名已存在"}, 400); return
                    
                    # 更新全局档案：删掉旧的，创建新的
                    old_profile = vdata.get("staff_profiles", {}).pop(old_name, None)
                    profile = old_profile or _ensure_video_staff_profile(vdata, new_name, "兼职" if "兼职" in new_name else "全职")
                    profile["name"] = new_name
                    vdata["staff_profiles"][new_name] = profile
                    
                    # 更新所有月份的人员列表和排期
                    for mdata in vdata.get("months", {}).values():
                        staff = mdata.get("staff", [])
                        for s in staff:
                            if s.get("name") == old_name:
                                s["name"] = new_name
                            # 也更新排期里的关联项目中的人员名
                            for a in s.get("assignments", []):
                                if a.get("name") == old_name:
                                    a["name"] = new_name
                        # 更新项目 staff_by_date 中的人员名
                        for p in mdata.get("projects", []):
                            if p.get("owner") == old_name:
                                p["owner"] = new_name
                            for task in [p] + (p.get("subtasks") or []):
                                for node in task.get("timeline") or []:
                                    if node.get("staff") == old_name:
                                        node["staff"] = new_name
                            for cost in p.get("costs") or []:
                                if cost.get("staff_name") == old_name:
                                    cost["staff_name"] = new_name
                            sbd = p.get("staff_by_date", {})
                            for day, items in sbd.items():
                                for item in items:
                                    if item.get("name") == old_name:
                                        item["name"] = new_name
                else:
                    # 名字没变，正常更新（或新增人员）
                    is_new = new_name not in vdata.get("staff_profiles", {})
                    profile = _ensure_video_staff_profile(vdata, new_name, "兼职" if "兼职" in new_name else "全职")
                    
                    # ✅ 新增人员：自动添加到所有后续月份的人员列表
                    if is_new:
                        months_sorted = sorted(vdata.get("months", {}).keys())
                        # 先找该人员在哪个月份被添加（从前往后找第一个没有该人员的月份？反向逻辑：从有该人员的月份开始往后）
                        # 简化逻辑：从当前系统选中月份开始，或从所有月份中找该人员不存在的都加上？
                        # 按用户需求：以后每新增一个人，都在后续月份里同步增加
                        # 这里我们把新增人员添加到所有月份（保证完整）
                        for month_key in months_sorted:
                            mdata = vdata["months"][month_key]
                            staff = mdata.setdefault("staff", [])
                            existing_names = {s.get("name") for s in staff}
                            if new_name not in existing_names:
                                staff.append({
                                    "name": new_name,
                                    "status": "空闲",
                                    "assignment_count": 0,
                                    "busy_days": 0,
                                    "rest_count": 0,
                                    "today": [],
                                    "next_assignment": None,
                                    "assignments": []
                                })
                
                allowed = {"phone", "basic", "skills", "style", "address", "day_rate", "half_day_rate", "note", "employment", "roles"}
                updates = body.get("profile") or {}
                if "field" in body:
                    updates[str(body.get("field"))] = body.get("value", "")
                for k, v in updates.items():
                    if k in allowed:
                        if k == "roles":
                            if isinstance(v, list):
                                profile[k] = [str(x).strip() for x in v if str(x).strip() in VIDEO_ROLE_OPTIONS]
                            else:
                                profile[k] = [x.strip() for x in str(v or "").replace("，", ",").split(",") if x.strip() in VIDEO_ROLE_OPTIONS]
                        else:
                            profile[k] = str(v or "").strip()
                profile["name"] = new_name
                save_video_data_file(vdata)
                self._send_json({"success": True, "profile": profile})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/staff-profile-delete":
            try:
                body = self._read_body()
                name = str(body.get("name", "")).strip()
                if not name:
                    self._send_json({"error": "缺少人员姓名"}, 400); return
                vdata = load_video_data_file()
                
                for mdata in vdata.get("months", {}).values():
                    has_schedule = any(s.get("name") == name and s.get("assignments") for s in mdata.get("staff", []))
                    has_project = any(p.get("owner") == name or any(c.get("staff_name") == name for c in p.get("costs", [])) or any(t.get("staff") == name for task in [p] + (p.get("subtasks") or []) for t in task.get("timeline", [])) for p in mdata.get("projects", []))
                    if has_schedule or has_project:
                        self._send_json({"error": "人员存在历史排期、项目或成本，请保留档案并使用挂起功能"}, 409); return
                # 从全局档案删除
                if "staff_profiles" in vdata and name in vdata["staff_profiles"]:
                    del vdata["staff_profiles"][name]
                
                # 从所有月份的人员列表和排期删除
                for mdata in vdata.get("months", {}).values():
                    staff = mdata.get("staff", [])
                    mdata["staff"] = [s for s in staff if s.get("name") != name]
                    
                    # 也从项目 staff_by_date 中删除
                    for p in mdata.get("projects", []):
                        sbd = p.get("staff_by_date", {})
                        for day, items in sbd.items():
                            sbd[day] = [item for item in items if item.get("name") != name]
                
                save_video_data_file(vdata)
                self._send_json({"success": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/staff-profile-suspend":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                name = str(body.get("name", "")).strip()
                suspended = bool(body.get("suspended", False))
                if not month or not name:
                    self._send_json({"error": "缺少月份或人员姓名"}, 400); return
                vdata = load_video_data_file()
                _ensure_video_defaults(vdata)
                
                # 只针对指定月份设置挂起状态
                mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
                staff = mdata.setdefault("staff", [])
                person = next((s for s in staff if s.get("name") == name), None)
                if person:
                    person["suspended"] = suspended
                else:
                    # 如果该月份没有该人员，创建一个
                    staff.append({
                        "name": name,
                        "status": "空闲",
                        "assignment_count": 0,
                        "busy_days": 0,
                        "rest_count": 0,
                        "today": [],
                        "next_assignment": None,
                        "assignments": [],
                        "suspended": suspended
                    })
                
                save_video_data_file(vdata)
                self._send_json({"success": True, "month": month, "name": name, "suspended": suspended})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/staff-day-save":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                name = str(body.get("name", "")).strip()
                day = str(body.get("date", "")).strip()
                blocks = body.get("blocks", [])
                if not month or not name or not _valid_video_month_day(month, day):
                    self._send_json({"error": "缺少人员或日期不属于所选月份"}, 400); return
                vdata = load_video_data_file()
                _ensure_video_defaults(vdata)
                mdata = vdata.setdefault("months", {}).setdefault(month, {"month": month, "dates": [], "projects": [], "staff": []})
                staff = mdata.setdefault("staff", [])
                person = next((s for s in staff if s.get("name") == name), None)
                if not person:
                    person = {"name": name, "assignments": []}
                    staff.append(person)
                    _ensure_video_staff_profile(vdata, name, "兼职" if "兼职" in name else "全职")
                _video_validate_link_input(vdata, month, day, blocks or [], employee=name)
                # 单日编辑应展示/保存该员工当天全部时间段；保存时覆盖当天所有旧记录（含Excel原始记录），否则无法删除/修改原排期。
                old_day_assignments = [a for a in person.setdefault("assignments", []) if a.get("date") == day]
                # 保留子任务排期：子任务归子任务编辑器管，人员侧整日覆盖不删子任务条目
                assignments = [a for a in person.setdefault("assignments", []) if a.get("date") != day or a.get("subtask_id") is not None]
                projects = {str(p.get("row")): p for p in mdata.get("projects", [])}
                for b in blocks or []:
                    start = str(b.get("start", "")).strip()
                    end = str(b.get("end", "")).strip()
                    kind = _video_task_category(b.get("content", ""), str(b.get("kind", "")).strip() or "拍摄")
                    content = str(b.get("content", "")).strip()
                    prow = str(b.get("project_row", "") or "").strip()
                    pname = str(b.get("project_name", "") or "").strip()
                    time_slot = str(b.get("time_slot", "") or "").strip()
                    break_type = str(b.get("break_type", "") or "").strip()
                    break_custom = str(b.get("break_custom", "") or "").strip()
                    # Explicit project_row only; task text is not an identity.
                    if prow and prow not in projects:
                        self._send_json({"error": "关联项目不存在，请刷新并重新选择项目"}, 409); return
                    if prow:
                        pname = projects[prow].get("name", "")
                    # 防御性剥离历史残留的「项目名｜」前缀（v3.52 及以前 staff-day-save 曾自动拼接，导致地点/任务与关联项目重复）；剥后为空则保留原文
                    if pname and (content == pname or content.startswith(pname + "｜") or content.startswith(pname + "|")):
                        _nc = content[len(pname):].lstrip("｜|:： \t")
                        if _nc:
                            content = _nc
                    link_id = str(b.get("link_id", "") or "").strip() if prow else ""
                    if prow and not link_id:
                        link_id = _new_link_id()
                    if not (start or end or content or prow):
                        continue
                    assignments.append({
                        "date": day, "time": (start + "-" + end).strip("-"), "start": start, "end": end,
                        "kind": kind, "content": content, "source": "manual",
                        "project_row": int(prow) if prow.isdigit() else prow, "project_name": pname,
                        "time_slot": time_slot,
                        "break_type": break_type, "break_custom": break_custom,
                        "billing": str(b.get("billing") or "自动"), "custom_amount": str(b.get("custom_amount") or ""),
                        "equipment": str(b.get("equipment") or "公司提供"),
                        "link_id": link_id,
                    })
                person["assignments"] = assignments
                _recompute_video_staff_member(person)
                # 双向联动：同步到项目排期
                _sync_staff_to_projects(vdata, month, day, name,
                    [a for a in old_day_assignments if a.get("subtask_id") is None],
                    [a for a in assignments if a.get("date") == day and a.get("subtask_id") is None])
                if day not in mdata.setdefault("dates", []):
                    mdata["dates"].append(day); mdata["dates"] = sorted(mdata["dates"])
                # ─── 自动同步排期到项目成本 ───
                _auto_sync_staff_costs(vdata, month, day, name, [a for a in person.get("assignments", []) if a.get("date") == day])
                save_video_data_file(vdata)
                self._send_json({"success": True, "staff": person})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return


        if path == "/api/video-schedule/staff-transfer":
            try:
                body = self._read_body()
                data = load_video_data_file()
                _video_transfer_assignment(data, str(body.get("month", "")), str(body.get("source", "")),
                    str(body.get("target", "")), str(body.get("old_date", "")), str(body.get("new_date", "")),
                    str(body.get("link_id", "")), body.get("expected"))
                save_video_data_file(data)
                self._send_json({"success": True})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/staff-day-move":
            try:
                body = self._read_body()
                month = str(body.get("month", "")).strip()
                name = str(body.get("name", "")).strip()
                old_day = str(body.get("old_date", "")).strip()
                new_day = str(body.get("new_date", "")).strip()
                index = int(body.get("index", -1))
                if not month or not name or not (_valid_video_month_day(month, old_day) and _valid_video_month_day(month, new_day)) or old_day == new_day:
                    self._send_json({"error": "请选择同月内两个不同日期及人员"}, 400); return
                vdata = load_video_data_file()
                mdata = vdata.get("months", {}).get(month, {})
                person = next((s for s in mdata.get("staff", []) if s.get("name") == name), None)
                if not person:
                    self._send_json({"error": "人员不存在"}, 404); return
                _recompute_video_staff_member(person)
                day_items = [a for a in person.get("assignments", []) if a.get("date") == old_day]
                if index != -1 and not 0 <= index < len(day_items):
                    self._send_json({"error": "排期索引无效，请刷新后重试"}, 400); return
                targets = day_items if index == -1 else [day_items[index]]
                targets = [a for a in targets if a.get("subtask_id") is None]
                if not targets:
                    self._send_json({"error": "该日期仅剩子任务排期，请到项目排期的子任务里编辑"}, 400); return
                _video_validate_link_input(vdata, month, old_day, targets, employee=name)
                for a in targets:
                    a["date"] = new_day
                    a["source"] = a.get("source") or "manual"
                _recompute_video_staff_member(person)
                # 同步成本：清理旧日期、重建新日期
                old_blocks = [a for a in person.get("assignments", []) if a.get("date") == old_day]
                _auto_sync_staff_costs(vdata, month, old_day, name, old_blocks)
                new_blocks = [a for a in person.get("assignments", []) if a.get("date") == new_day]
                _auto_sync_staff_costs(vdata, month, new_day, name, new_blocks)
                # 双向联动：把关联的项目节点也移动到新日期
                moved_ids = {a.get("link_id") for a in targets if a.get("link_id")}
                if moved_ids:
                    for p in mdata.setdefault("projects", []):
                        changed = False
                        for t in p.setdefault("timeline", []):
                            if t.get("link_id") in moved_ids and str(t.get("date", "")).strip() == old_day:
                                t["date"] = new_day
                                changed = True
                        if changed:
                            _sync_video_project_dates(p)
                if new_day not in mdata.setdefault("dates", []):
                    mdata["dates"].append(new_day); mdata["dates"] = sorted(mdata["dates"])
                save_video_data_file(vdata)
                self._send_json({"success": True, "staff": person})
            except _VideoSyncConflict as e:
                self._send_json({"error": str(e)}, 409)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        if path == "/api/video-schedule/import":
            try:
                import shutil, zipfile
                try:
                    fn, content = self._read_video_excel_upload()
                    with zipfile.ZipFile(io.BytesIO(content)) as archive:
                        entries = archive.infolist()
                        if len(entries) > 10000 or sum(x.file_size for x in entries) > 256 * 1024 * 1024:
                            raise OverflowError("Excel解压内容过大")
                        if "xl/workbook.xml" not in archive.namelist():
                            raise ValueError("不是有效的Excel工作簿")
                except OverflowError as e:
                    self._send_json({"error": str(e)}, 413); return
                except (ValueError, zipfile.BadZipFile) as e:
                    self._send_json({"error": "Excel文件无效：" + str(e)}, 400); return
                os.makedirs(VIDEO_UPLOAD_DIR, exist_ok=True)
                os.makedirs(os.path.join(VIDEO_DIR, "backups"), exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                upload_path = os.path.join(VIDEO_UPLOAD_DIR, f"{ts}_{fn}")
                with open(upload_path, "wb") as f:
                    f.write(content)
                old_data = None
                if os.path.exists(VIDEO_DATA_FILE):
                    bak = os.path.join(VIDEO_DIR, "backups", f"video_schedule_data_before_import_{ts}.json.bak")
                    shutil.copy2(VIDEO_DATA_FILE, bak)
                    old_data = load_video_data_file()
                sys.path.insert(0, VIDEO_DIR)
                from video_schedule_parser import parse_workbook, build_summary
                try:
                    new_data = parse_workbook(upload_path)
                except (ValueError, KeyError, zipfile.BadZipFile, OSError) as e:
                    self._send_json({"error": "无法解析Excel，请检查工作簿格式"}, 400); return
                if not any(m.get("dates") for m in new_data.get("months", {}).values()):
                    self._send_json({"error": "Excel 未识别到有效排期日期，原数据未修改"}, 400); return
                # Existing linked records depend on project row numbers; a workbook may reorder them.
                # Do not replace months containing records that cannot be losslessly reconciled.
                if old_data:
                    protected_months = _protected_video_import_months(old_data, new_data)
                    if protected_months:
                        self._send_json({"error": "以下月份含人工或关联排期、成本等记录，禁止覆盖导入：" + "、".join(protected_months)}, 409); return
                # 保留已手动修改的负责人/进度/优先级/备注 + 人员资料 + 人工小时排期
                if old_data:
                    new_data["staff_profiles"] = old_data.get("staff_profiles", {})
                    old_manual = {}
                    for om, oval in old_data.get("months", {}).items():
                        by_name = old_manual.setdefault(om, {})
                        for s in oval.get("staff", []):
                            manual = [a for a in s.get("assignments", []) if a.get("source") == "manual"]
                            if manual:
                                by_name.setdefault(s.get("name", ""), []).extend(manual)
                    for nm, people in old_manual.items():
                        if nm in new_data.get("months", {}):
                            staff = new_data["months"][nm].setdefault("staff", [])
                            for name, manual in people.items():
                                person = next((x for x in staff if x.get("name") == name), None)
                                if not person:
                                    person = {"name": name, "assignments": []}; staff.append(person)
                                person.setdefault("assignments", []).extend(manual)
                                _recompute_video_staff_member(person)
                    old_map = {}
                    for om, oval in old_data.get("months", {}).items():
                        for p in oval.get("projects", []):
                            key = (om, p.get("project_no") or "", p.get("name") or "")
                            old_map.setdefault(key, []).append(p)
                    from collections import Counter
                    incoming = Counter((nm, p.get("project_no") or "", p.get("name") or "")
                                       for nm, nval in new_data.get("months", {}).items() for p in nval.get("projects", []))
                    # Re-import must not silently discard a previously issued identity.
                    for key, candidates in old_map.items():
                        if key[0] not in new_data.get("months", {}):
                            continue
                        if any(p.get("project_uid") for p in candidates) and (
                            not str(key[1]).strip() or len(candidates) != 1 or incoming[key] != 1
                        ):
                            self._send_json({"error": "导入无法唯一保留历史项目身份，请先核对月份 " + key[0]}, 409); return
                    for nm, nval in new_data.get("months", {}).items():
                        for p in nval.get("projects", []):
                            candidates = old_map.get((nm, p.get("project_no") or "", p.get("name") or ""), [])
                            old = candidates[0] if len(candidates) == 1 else None
                            if old:
                                if old.get("project_uid"):
                                    p["project_uid"] = old["project_uid"]
                                for k in ("manual_note", "priority", "amount"):
                                    if old.get(k): p[k] = old.get(k)
                                # 若旧数据是人工改过的负责人/进度，继续保留
                                if old.get("owner") and old.get("owner") != p.get("owner"):
                                    p["owner"] = old.get("owner")
                                if old.get("stage") and old.get("stage") != p.get("stage"):
                                    p["stage"] = old.get("stage")
                    # Import replaces only months actually present in the workbook.
                    for om, oval in old_data.get("months", {}).items():
                        new_data["months"].setdefault(om, oval)
                _ensure_video_defaults(new_data)
                new_data["summary"] = build_summary(new_data["months"])
                save_video_data_file(new_data, backup=False)
                self._send_json({"success": True, "summary": new_data.get("summary", {})})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        # 其他接口需要验证
        if not self._check_auth():
            self._require_auth()
            return
        try:
            body = self._read_body()
        except Exception as e:
            self._send_json({"error": f"Invalid request: {e}"}, 400)
            return

        data = load_data()
        now = now_str()

        try:
            if path == "/api/client":
                name = body.get("name", "").strip()
                if not name: self._send_json({"error": "客户名不能为空"}, 400); return
                if any(c["name"] == name for c in data["clients"]):
                    self._send_json({"error": f"客户 {name} 已存在"}, 400); return
                client = {
                    "name": name, "tier": body.get("tier", "B"),
                    "source": body.get("source", ""), "total_value": int(body.get("total_value", 0)),
                    "repurchase_count": 0, "referral_count": 0,
                    "next_action": body.get("next_action", ""), "next_action_date": "",
                    "created_at": now, "updated_at": now,
                    "projects": [], "logs": [], "tags": [],
                    "wedding_date": body.get("wedding_date", ""),
                    "wedding_type": body.get("wedding_type", ""),
                    "phone": body.get("phone", ""), "birthday": body.get("birthday", ""),
                    "wechat_id": body.get("wechat_id", ""), "location": body.get("location", ""),
                    "background": "", "occupation": "", "preferences": "", "relationships": "", "birthday_2": "",
                }
                data["clients"].append(client)
                save_data(data)
                # Also save profile fields to separate file
                profile_fields = {}
                for k in list(PROFILE_FIELDS):
                    if k in client:
                        profile_fields[k] = client[k]
                if profile_fields:
                    save_client_profiles(name, profile_fields)
                self._send_json({"success": True, "client": client})

            elif path == "/api/client-update":
                """Update client fields (phone, wedding_date, etc.)"""
                name = body.get("name", "").strip()
                field = body.get("field", "").strip()
                raw_value = body.get("value", "")
                # Handle both string and array values
                if isinstance(raw_value, list):
                    value = raw_value
                else:
                    value = str(raw_value).strip()
                allowed = ["phone", "wedding_date", "wedding_type", "birthday", "birthday_2", "tier", "type", "source", "total_value", "next_action", "last_contact_date", "next_revisit_date", "wechat_id", "location", "profile", "contact_freq", "background", "occupation", "preferences", "relationships", "churn_reasons"]
                if not name or field not in allowed:
                    self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                if field == "total_value": value = int(value) if value else 0
                client[field] = value
                client["updated_at"] = now
                # Route profile fields to separate file
                if field in PROFILE_FIELDS:
                    save_client_profile(name, field, value)
                save_data(data)
                self._send_json({"success": True})

            elif path == "/api/project":
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                if not name or not project_name: self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                project = {"name": project_name, "stage": body.get("stage", "初次接触"),
                    "note": body.get("note", ""), "value": int(body.get("value", 0)),
                    "lost_reason": "", "lost_detail": "", "created_at": now, "updated_at": now}
                client["projects"].append(project)
                client["updated_at"] = now
                save_data(data)
                self._send_json({"success": True, "project": project})

            elif path == "/api/log":
                name = body.get("name", "").strip()
                content = body.get("content", "").strip()
                if not name or not content: self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                if "logs" not in client: client["logs"] = []
                le = {"date": now, "content": content}
                client["logs"].append(le)
                client["updated_at"] = now
                client["last_contact_date"] = now
                save_data(data)
                self._send_json({"success": True, "log": le})

            elif path == "/api/tier":
                name = body.get("name", "").strip()
                tier = body.get("tier", "B").strip().upper()
                if tier not in ("A", "B", "C"): self._send_json({"error": "无效等级"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                client["tier"] = tier; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True, "tier": tier})

            elif path == "/api/source":
                name = body.get("name", "").strip()
                source = body.get("source", "").strip()
                if not name: self._send_json({"error": "客户名不能为空"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                client["source"] = source; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True, "source": source})

            elif path == "/api/stage":
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                stage = body.get("stage", "").strip()
                if stage not in data["stages"]: self._send_json({"error": f"无效阶段: {stage}"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                project = next((p for p in client["projects"] if p["name"] == project_name), None)
                if not project: self._send_json({"error": f"项目 {project_name} 不存在"}, 400); return
                project["stage"] = stage; project["updated_at"] = now
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/lost":
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                reason = body.get("lost_reason", "").strip()
                detail = body.get("lost_detail", "").strip()
                client = next((c for c in data["clients"] if c["name"] == name), None)
                project = next((p for p in client["projects"] if p["name"] == project_name), None)
                if not project: self._send_json({"error": "项目不存在"}, 400); return
                project["stage"] = "流失"; project["lost_reason"] = reason
                project["lost_detail"] = detail; project["updated_at"] = now
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/value":
                name = body.get("name", "").strip()
                try: val = int(body.get("total_value", 0))
                except: self._send_json({"error": "金额格式错误"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                client["total_value"] = val; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/revisit":
                name = body.get("name", "").strip()
                client = next((c for c in data["clients"] if c["name"] == name), None)
                client["next_revisit_date"] = body.get("next_revisit_date", "").strip()
                client["revisit_count"] = int(body.get("revisit_count", client.get("revisit_count", 0)))
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/tracking":
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                client = next((c for c in data["clients"] if c["name"] == name), None)
                project = next((p for p in client.get("projects", []) if p["name"] == project_name), None)
                if not project: self._send_json({"error": "项目不存在"}, 400); return
                for k in ["next_follow_up_date", "last_follow_up_date"]:
                    if k in body: project[k] = body[k].strip()
                if "follow_up_count" in body:
                    project["follow_up_count"] = int(body.get("follow_up_count", project.get("follow_up_count", 0)))
                project["updated_at"] = now; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/project-field":
                """Update any project-level field (photographer, etc.)"""
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                field = body.get("field", "").strip()
                value = body.get("value", "").strip()
                allowed_fields = ["photographer", "assistant_photographer", "quick_editor", "note", "project_id", "prepayment", "final_payment", "cashback",
                    "photographer_1", "photographer_2", "photographer_3", "crew_notes",
                    "value", "final_payment_date", "final_payment_collector", "stage",
                    "wechat_id", "location", "tags", "equipment_need"]
                if not name or not project_name or field not in allowed_fields:
                    self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": "客户不存在"}, 400); return
                project = next((p for p in client.get("projects", []) if p["name"] == project_name), None)
                if not project: self._send_json({"error": "项目不存在"}, 400); return
                if field in ("prepayment", "final_payment", "cashback"):
                    project[field] = int(value) if value else 0
                else:
                    project[field] = value
                # Auto-calculate final_payment = value - prepayment
                if field in ("value", "prepayment"):
                    pv = int(project.get("value", 0) or 0)
                    pp = int(project.get("prepayment", 0) or 0)
                    project["final_payment"] = max(0, pv - pp)
                project["updated_at"] = now; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/staff-list":
                """Get all staff (from single-person fields + manually added)"""
                staff_set = set()
                for c in data["clients"]:
                    for p in c.get("projects", []):
                        for field in ["photographer_1", "photographer_2", "photographer_3", "quick_editor"]:
                            name = p.get(field, "")
                            if name: staff_set.add(name)
                # Also include any manually added staff
                for s in data.get("staff_list", []):
                    staff_set.add(s["name"])
                sorted_staff = sorted(staff_set)
                # Build detailed staff list with roles and counts
                staff_detail = []
                staff_info = {s["name"]: s for s in data.get("staff_list", [])}
                for name in sorted_staff:
                    si = staff_info.get(name, {})
                    role = si.get("role", "摄影师")
                    phone = si.get("phone", "")
                    notes = si.get("notes", "")
                    attribute = si.get("attribute", "公司")
                    assignments = []
                    for c in data["clients"]:
                        wd = c.get("wedding_date", "")
                        for p in c.get("projects", []):
                            for field in ["photographer_1", "photographer_2", "photographer_3", "quick_editor"]:
                                if p.get(field, "") == name:
                                    field_role = {"photographer_1": "主摄", "photographer_2": "副摄", "photographer_3": "三摄", "quick_editor": "快剪师"}.get(field, "摄影师")
                                    if role == "摄影师": role = field_role
                                    if wd:
                                        assignments.append({"date": wd, "client": c["name"], "type": c.get("wedding_type", ""), "role": field_role})
                    staff_detail.append({"name": name, "role": role, "phone": phone, "notes": notes, "attribute": attribute, "total_assignments": len(assignments), "assignments": assignments})
                self._send_json({"staff": staff_detail, "total": len(staff_detail)})

            elif path == "/api/staff-add":
                name = body.get("name", "").strip()
                role = body.get("role", "摄影师").strip()
                attribute = body.get("attribute", "公司").strip()
                if not name: self._send_json({"error": "名称不能为空"}, 400); return
                if "staff_list" not in data: data["staff_list"] = []
                if any(s["name"] == name for s in data["staff_list"]):
                    self._send_json({"error": f"{name} 已存在"}, 400); return
                data["staff_list"].append({"name": name, "role": role, "phone": "", "notes": "", "attribute": attribute})
                save_data(data)
                save_staff_data(data["staff_list"])
                self._send_json({"success": True})

            elif path == "/api/staff-delete":
                name = body.get("name", "").strip()
                if not name: self._send_json({"error": "名称不能为空"}, 400); return
                if "staff_list" not in data: data["staff_list"] = []
                before = len(data["staff_list"])
                data["staff_list"] = [s for s in data["staff_list"] if s["name"] != name]
                if len(data["staff_list"]) == before:
                    self._send_json({"error": f"{name} 不存在"}, 400); return
                save_data(data)
                save_staff_data(data["staff_list"])
                self._send_json({"success": True})

            elif path == "/api/staff-update":
                """Update staff fields (role, phone, notes, attribute)"""
                name = body.get("name", "").strip()
                field = body.get("field", "").strip()
                value = body.get("value", "").strip()
                if not name or field not in ("role", "phone", "notes", "attribute", "unit_price"):
                    self._send_json({"error": "参数不完整"}, 400); return
                if "staff_list" not in data: data["staff_list"] = []
                staff = next((s for s in data["staff_list"] if s["name"] == name), None)
                if not staff: self._send_json({"error": f"{name} 不存在"}, 400); return
                staff[field] = value
                save_data(data)
                save_staff_data(data["staff_list"])
                self._send_json({"success": True})

            elif path == "/api/tags":
                name = body.get("name", "").strip()
                action = body.get("action", "add"); tag = body.get("tag", "").strip()
                if not name or not tag: self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if "tags" not in client: client["tags"] = []
                if action == "add" and tag not in client["tags"]: client["tags"].append(tag)
                elif action == "remove": client["tags"] = [t for t in client["tags"] if t != tag]
                client["updated_at"] = now; save_data(data)
                save_client_profile(name, "tags", client["tags"])
                self._send_json({"success": True, "tags": client["tags"]})

            elif path == "/api/confirm-revisit":
                name = body.get("name", "").strip()
                client = next((c for c in data["clients"] if c["name"] == name), None)
                best_stage = "初次接触"
                for p in client.get("projects", []):
                    s = p.get("stage", "初次接触")
                    if s in data["stages"] and data["stages"].index(s) < data["stages"].index(best_stage):
                        best_stage = s
                sug = suggested_revisit_date(best_stage, client.get("last_contact_date", ""))
                if sug: client["next_revisit_date"] = sug; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True, "suggested_date": sug})

            elif path == "/api/reorder":
                """卡片同列拖拽排序 — 保存项目顺序"""
                name = body.get("name", "").strip()
                project_names = body.get("projects", [])
                client = next((c for c in data["clients"] if c["name"] == name), None)
                if not client: self._send_json({"error": "客户不存在"}, 400); return
                # Reorder projects by given name list
                proj_map = {p["name"]: p for p in client["projects"]}
                ordered = []
                for pn in project_names:
                    if pn in proj_map:
                        ordered.append(proj_map[pn])
                # Add any projects not in the reorder list
                for p in client["projects"]:
                    if p["name"] not in project_names:
                        ordered.append(p)
                client["projects"] = ordered
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/staff-schedule":
                """Update per-person time/location for a project"""
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                person = body.get("person", "").strip()
                field = body.get("field", "").strip()
                value = body.get("value", "").strip()
                if not name or not project_name or not person or field not in ("time","location"):
                    self._send_json({"error": "参数不完整"}, 400); return
                client = next((c for c in data["clients"] if c["name"] == name), None)
                project = next((p for p in client.get("projects", []) if p["name"] == project_name), None)
                if not project: self._send_json({"error": "项目不存在"}, 400); return
                if "staff_schedule" not in project: project["staff_schedule"] = {}
                if person not in project["staff_schedule"]: project["staff_schedule"][person] = {}
                project["staff_schedule"][person][field] = value
                # Aggregate all staff schedules into project location
                project["location"] = aggregate_staff_locations(project)
                project["updated_at"] = now; client["updated_at"] = now; save_data(data)
                self._send_json({"success": True, "aggregated_location": project["location"]})

            elif path == "/api/reminder-check":
                """Toggle reminder checkbox"""
                cname = body.get("cname", "").strip()
                reminder_key = body.get("key", "").strip()
                checked = body.get("checked", False)
                client = next((c for c in data["clients"] if c["name"] == cname), None)
                if not client: self._send_json({"error": "客户不存在"}, 400); return
                if "reminders_done" not in client: client["reminders_done"] = []
                if checked and reminder_key not in client["reminders_done"]:
                    client["reminders_done"].append(reminder_key)
                elif not checked and reminder_key in client["reminders_done"]:
                    client["reminders_done"].remove(reminder_key)
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True})

            elif path == "/api/lost-reasons":
                self._send_json({"reasons": LOST_REASONS})

            elif path == "/api/delete-client":
                name = body.get("name", "").strip()
                before = len(data["clients"])
                data["clients"] = [c for c in data["clients"] if c["name"] != name]
                if len(data["clients"]) == before:
                    self._send_json({"error": f"客户 {name} 不存在"}, 400); return
                save_data(data)
                delete_client_profile(name)
                self._send_json({"success": True, "deleted": name})

            elif path == "/api/delete-project":
                name = body.get("name", "").strip()
                project_name = body.get("project_name", "").strip()
                client = next((c for c in data["clients"] if c["name"] == name), None)
                before = len(client["projects"])
                client["projects"] = [p for p in client["projects"] if p["name"] != project_name]
                if len(client["projects"]) == before:
                    self._send_json({"error": "项目不存在"}, 400); return
                client["updated_at"] = now; save_data(data)
                self._send_json({"success": True, "deleted": project_name})

            elif path == "/api/delete-log":
                name = body.get("name", "").strip()
                log_index = body.get("log_index")
                client = next((c for c in data["clients"] if c["name"] == name), None)
                try:
                    idx = int(log_index)
                    removed = client["logs"].pop(idx)
                    client["updated_at"] = now; save_data(data)
                    self._send_json({"success": True, "deleted": removed})
                except: self._send_json({"error": "无效的日志索引"}, 400)

            elif path == "/api/refresh":
                data = load_data()
                self._send_json(self._enrich_data(data))

            else:
                self._send_json({"error": f"Unknown endpoint: {path}"}, 404)

        except Exception as e:
            self._send_json({"error": str(e)}, 500)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def log_message(self, format, *args): pass

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingServer(("0.0.0.0", port), CRMHandler)
    print(f"CRM Server v4.04 (HRPM+婚礼CRM+EOS+石化/采一/采四任务+场地档案) running on http://0.0.0.0:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()
