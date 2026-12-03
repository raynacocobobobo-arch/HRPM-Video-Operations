#!/usr/bin/env python3
"""Apply HRPM consistency fixes after the first baseline patch."""
from pathlib import Path
import sys

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'source' / 'hrpm'


def replace(s, old, new):
    if s.count(old) != 1:
        raise SystemExit('Unexpected baseline; nothing written: ' + old[:90])
    return s.replace(old, new, 1)


def transform(s):
    s = replace(s, 'import hashlib, secrets\n', 'import hashlib, secrets\nimport threading, tempfile\nfrom functools import wraps\n')
    s = replace(s, 'def load_video_data_file():\n', '''_VIDEO_WRITE_LOCK = threading.RLock()


class _VideoSyncConflict(Exception):
    pass


def _video_locked(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        with _VIDEO_WRITE_LOCK:
            return fn(*args, **kwargs)
    return run


@_video_locked
def load_video_data_file():
''')
    s = replace(s, 'def save_video_data_file(data, backup=True):', '@_video_locked\ndef save_video_data_file(data, backup=True):')
    s = replace(s, '''    tmp = VIDEO_DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, VIDEO_DATA_FILE)''', '''    fd, tmp = tempfile.mkstemp(prefix=".video_schedule_", suffix=".tmp", dir=VIDEO_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\\n")
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(VIDEO_DATA_FILE):
            os.chmod(tmp, os.stat(VIDEO_DATA_FILE).st_mode & 0o777)
        os.replace(tmp, VIDEO_DATA_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)''')
    s = replace(s, '''    def do_POST(self):
        parsed = urlparse(self.path)''', '''    def do_POST(self):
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
        parsed = urlparse(self.path)''')
    s = replace(s, 'def _pull_eos_to_hrpm(', '@_video_locked\ndef _pull_eos_to_hrpm(')
    # Early helpers are defined before the lock decorator; the HTTP wrapper covers them.
    s = replace(s, '''            if str(_p.get("project_no", "")).strip() == project_no or str(_p.get("eos_id", "")) == str(key):''', '''            if (str(_p.get("project_no", "")).strip() == project_no
                    or (key is not None and str(key).strip() and str(_p.get("eos_id", "")) == str(key))):''')
    start = s.index('def _petro_clear_hrpm_refs(refs, pf=None):')
    end = s.index('\n\ndef _load_project_center():', start)
    s = s[:start] + '''def _petro_clear_hrpm_refs(refs, pf=None):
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
''' + s[end:]
    return s


def main():
    path = ROOT / 'code' / 'server.py'
    raw = path.read_bytes().decode('utf-8')
    sep = '\r\n' if '\r\n' in raw else '\n'
    source = raw.replace('\r\n', '\n')
    result = transform(source)
    compile(result, str(path), 'exec')
    path.write_bytes(result.replace('\n', sep).encode('utf-8'))
    print('Patched:', path)


if __name__ == '__main__':
    main()
