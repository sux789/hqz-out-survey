# -*- coding: utf-8 -*-
"""林地外业调查 — Flask 应用工厂（gateway 可挂载，参考 hqz-exp-survey 架构）。

核心能力：
- 基础数据（Excel 第一个 sheet）小班列表 + 「小班号之后」按表头逐行录入（PUT survey）
- 每个小班拍照（压缩+水印+EXIF，前端完成后上传）→ 本地保留 + 腾讯云 COS（App 隔离前缀 out-survey/）
- 每个小班卫星轨迹记录 → 保存/上传（PUT track）与 GPX 导出
- /admin 后台：Excel 新上传/覆盖更新（按唯一ID列对齐、保留录入数据/照片/轨迹）、
  下载源文件、导出 Excel、下载 SHP（zip）、COS 配置与照片上云状态/重试、审计日志
"""
import io
import json
import math
import os
import re
import sqlite3
import sys as _sys
import importlib.util as _ilu
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

from flask import (
    Blueprint, Flask, Response, g, has_request_context, jsonify, redirect, render_template,
    request, send_file,
)
from werkzeug.exceptions import RequestEntityTooLarge

# ── gateway 共存：本地模块加唯一前缀注册，避免污染公共 sys.modules ─────────
_LOCAL_DIR = Path(__file__).resolve().parent
_PREFIX = "outsurvey_"


def _local_module(name):
    full = _PREFIX + name
    if full not in _sys.modules:
        spec = _ilu.spec_from_file_location(full, str(_LOCAL_DIR / f"{name}.py"))
        module = _ilu.module_from_spec(spec)
        _sys.modules[full] = module
        spec.loader.exec_module(module)
    return _sys.modules[full]


auth = _local_module("auth")
audit = _local_module("audit")
_param_parser = _local_module("param_parser")
_workbook = _local_module("workbook")
_calc = _local_module("calculations")
_export = _local_module("export_xlsx")
_photo_names = _local_module("photo_names")
_cos_client = _local_module("cos_client")
cloud_sync = _local_module("cloud_sync")
_shp = _local_module("shp_export")

ASSET_VERSION = "v1.0.1"
APP_NAME = "林地外业调查"

default_params = _param_parser.default_params
public_params = _param_parser.public_params
WorkbookError = _workbook.WorkbookError
parse_workbook = _workbook.parse_workbook
public_columns = _workbook.public_columns
validate_field = _workbook.validate_field
uid_text = _workbook.uid_text
json_value = _workbook.json_value
template_key_fields = _workbook.template_key_fields
haversine_distance = _calc.haversine_distance
centroid = _calc.centroid

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    columns_json TEXT NOT NULL DEFAULT '[]',
    params_json TEXT NOT NULL DEFAULT '{}',
    uploaded_at TEXT NOT NULL,
    uploader TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    revision INTEGER NOT NULL DEFAULT 1,
    id_column TEXT NOT NULL DEFAULT '小班号',
    fid_auto INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS subcompartments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_row INTEGER NOT NULL,
    uid TEXT NOT NULL DEFAULT '',
    natural_key TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{}',
    survey_json TEXT NOT NULL DEFAULT '{}',
    track_json TEXT NOT NULL DEFAULT '[]',
    track_updated_at TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    UNIQUE(project_id, source_row)
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subcompartment_id INTEGER NOT NULL REFERENCES subcompartments(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL,
    subdir TEXT NOT NULL DEFAULT '',
    stored_path TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    original_size INTEGER NOT NULL DEFAULT 0,
    width INTEGER,
    height INTEGER,
    lat REAL,
    lng REAL,
    accuracy REAL,
    taken_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    uploaded_by TEXT NOT NULL DEFAULT '',
    cos_state TEXT NOT NULL DEFAULT 'local',
    cos_key TEXT NOT NULL DEFAULT '',
    cos_error TEXT NOT NULL DEFAULT '',
    cos_uploaded_at TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
"""

MIGRATIONS = (
    ("projects", "id_column", "TEXT NOT NULL DEFAULT '小班号'"),
    ("projects", "fid_auto", "INTEGER NOT NULL DEFAULT 0"),
    ("photos", "subdir", "TEXT NOT NULL DEFAULT ''"),
    ("photos", "cos_state", "TEXT NOT NULL DEFAULT 'local'"),
    ("photos", "cos_key", "TEXT NOT NULL DEFAULT ''"),
    ("photos", "cos_error", "TEXT NOT NULL DEFAULT ''"),
    ("photos", "cos_uploaded_at", "TEXT NOT NULL DEFAULT ''"),
    ("photos", "retry_count", "INTEGER NOT NULL DEFAULT 0"),
    ("photos", "width", "INTEGER"),
    ("photos", "height", "INTEGER"),
    ("photos", "accuracy", "REAL"),
)

MAX_PHOTO_BYTES = 12 * 1024 * 1024


def parse_blob(filename, blob):
    suffix = Path(filename).suffix.lower()
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        handle.write(blob)
        handle.close()
        return parse_workbook(Path(handle.name))
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def discard_on_error(path, action):
    """先落盘再写库；写库失败时删文件，避免留下无主孤儿文件。"""
    try:
        return action()
    except Exception:
        Path(path).unlink(missing_ok=True)
        raise


class _EmptyPathFix:
    """网关剥前缀后 PATH_INFO 可能为空串，归一为 /（避免 308 到 http）。"""

    def __init__(self, app):
        self.app = app

    def __getattr__(self, name):
        return getattr(self.app, name)

    def __call__(self, environ, start_response):
        if environ.get("PATH_INFO", "") == "":
            environ["PATH_INFO"] = "/"
        return self.app(environ, start_response)


def create_app(prefix="", test_config=None):
    app = Flask(__name__)
    bp = Blueprint("out", __name__)
    instance = Path(app.instance_path)
    forest_secret, forest_db = auth.forest_settings(instance)
    app.config.from_mapping(
        DATABASE=str(instance / "out_survey.sqlite3"),
        UPLOAD_DIR=str(instance / "uploads"),
        PHOTO_DIR=str(instance / "photos"),
        BACKUP_DIR=str(instance / "backups"),
        MAX_CONTENT_LENGTH=36 * 1024 * 1024,
        SECRET_KEY=forest_secret,
        FOREST_DB=forest_db,
        LOCAL_DEV_USER=os.environ.get("OUT_LOCAL_USER", ""),
        SEED_XLSX=os.environ.get("OUT_SEED_XLSX", str(_LOCAL_DIR / "data" / "工作簿1.xlsx")),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_PATH="/",
        SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,
    )
    if test_config:
        app.config.update(test_config)
    if prefix:
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["PREFERRED_URL_SCHEME"] = "https"
    for key in ("UPLOAD_DIR", "PHOTO_DIR", "BACKUP_DIR"):
        Path(app.config[key]).mkdir(parents=True, exist_ok=True)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"], timeout=15.0)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
            g.db.execute("PRAGMA busy_timeout = 15000")
        return g.db

    @app.teardown_appcontext
    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        db = get_db()
        db.executescript(SCHEMA)
        db.executescript(audit.SCHEMA)
        for table, column, ddl in MIGRATIONS:
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        try:
            mode = db.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                app.logger.warning("SQLite journal_mode 仍为 %s", mode)
        except sqlite3.DatabaseError as exc:
            app.logger.warning("启用 WAL 失败，继续用默认日志模式：%s", exc)
        db.commit()

    with app.app_context():
        init_db()

    # ── 通用工具 ─────────────────────────────────────────────
    def now_iso():
        return datetime.now(timezone.utc).isoformat()

    def now_local():
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def load_json(text, label, default=None):
        if text is None or not str(text).strip():
            if default is None:
                raise WorkbookError(f"{label}为空，记录不完整")
            return default
        try:
            return json.loads(text)
        except (TypeError, ValueError) as exc:
            raise WorkbookError(
                f"{label}已损坏（JSON 无法解析），请用 instance/backups 里的备份恢复该记录"
            ) from exc

    def log_audit(action, *, user=None, project_id="", sub_id=None, target="",
                  detail=None, ok=True, error=""):
        try:
            if user is None:
                user = auth.current_user()
        except Exception:
            user = None
        actor = user if isinstance(user, dict) else {}
        headers = request.headers if has_request_context() else {}
        forwarded = (headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        saved = audit.log_event(
            get_db(), actor=actor.get("username", ""), role=actor.get("role", ""),
            action=action, project_id=project_id or "", sub_id=sub_id,
            target=target or "", detail=detail or {},
            client_at=(headers.get("X-Client-At") or "")[:40],
            device_id=(headers.get("X-Device-Id") or "")[:64],
            client_version=(headers.get("X-Client-Version") or "")[:40],
            source="online", ip=forwarded or (request.remote_addr if has_request_context() else "") or "",
            user_agent=headers.get("User-Agent", ""), ok=ok, error=error,
        )
        if not saved:
            app.logger.warning("写操作日志失败：%s（不影响业务写入）", action)

    def params_of(row):
        try:
            stored = json.loads(row["params_json"] or "{}")
        except (TypeError, ValueError):
            app.logger.warning("项目 %s 的程序参数损坏，已回退默认参数", row["id"])
            stored = {}
        merged = default_params()
        merged.update({k: v for k, v in stored.items() if k in merged})
        return public_params(merged)

    def columns_of(row):
        return load_json(row["columns_json"], f"项目「{row['filename']}」的列定义", [])

    def project_json(row):
        db = get_db()
        count = db.execute(
            "SELECT COUNT(*) FROM subcompartments WHERE project_id = ?", (row["id"],)
        ).fetchone()[0]
        photos = db.execute(
            "SELECT COUNT(*) FROM photos WHERE project_id = ?", (row["id"],)
        ).fetchone()[0]
        cos_ok = db.execute(
            "SELECT COUNT(*) FROM photos WHERE project_id = ? AND cos_state = 'cos_ok'",
            (row["id"],),
        ).fetchone()[0]
        return {
            "id": row["id"],
            "filename": row["filename"],
            "uploaded_at": row["uploaded_at"],
            "uploader": row["uploader"] or "",
            "subcompartment_count": count,
            "photo_count": photos,
            "photo_cos_count": cos_ok,
            "params": params_of(row),
            "columns": columns_of(row),
            "id_column": row["id_column"] or "小班号",
            "fid_auto": bool(row["fid_auto"]),
            "is_active": row["is_active"] if "is_active" in row.keys() else 1,
            "revision": int(row["revision"] or 1),
        }

    def effective_of(row):
        data = load_json(row["data_json"], f"小班 id={row['id']} 的原始行数据", {})
        overrides = load_json(row["survey_json"], f"小班 id={row['id']} 的录入数据", {})
        merged = dict(data)
        if isinstance(overrides, dict):
            merged.update(overrides)
        return data, overrides if isinstance(overrides, dict) else {}, merged

    def key_fields(columns, fields):
        result = {}
        for column in columns:
            if column.get("key"):
                result[column["key"]] = fields.get(column["name"], "")
        return result

    def photo_json(photo):
        return {
            "id": photo["id"],
            "url": f"photos/{photo['id']}",
            "filename": photo["filename"],
            "subdir": photo["subdir"],
            "cos_state": photo["cos_state"],
            "cos_ok": photo["cos_state"] == "cos_ok",
            "cos_error": photo["cos_error"] or "",
            "cos_key": photo["cos_key"] or "",
            "size": photo["size"],
            "original_size": photo["original_size"],
            "lat": photo["lat"],
            "lng": photo["lng"],
            "taken_at": photo["taken_at"],
            "created_at": photo["created_at"],
            "uploaded_by": photo["uploaded_by"],
        }

    def photos_of_sub(sub_id):
        return get_db().execute(
            "SELECT * FROM photos WHERE subcompartment_id = ? ORDER BY id DESC", (sub_id,)
        ).fetchall()

    def sub_summary(row, project, photos_count=0, cos_ok=0):
        columns = columns_of(project)
        data, overrides, fields = effective_of(row)
        editable = [c["name"] for c in columns if c.get("editable")]
        filled = sum(1 for name in editable if str(fields.get(name, "")).strip() != "")
        track = load_json(row["track_json"], f"小班 id={row['id']} 的轨迹", [])
        return {
            "id": row["id"],
            "source_row": row["source_row"],
            "uid": row["uid"] or str(row["id"]),
            "natural_key": row["natural_key"],
            "fields": fields,
            "overrides": overrides,
            "base_fields": {name: data.get(name) for name in editable},
            "filled_count": filled,
            "editable_total": len(editable),
            "overridden_count": len(overrides),
            "has_survey": bool(overrides),
            "photo_count": photos_count,
            "photo_cos_count": cos_ok,
            "track_points": len(track),
            "track_distance": haversine_distance(track),
            "updated_at": row["updated_at"] or "",
            "updated_by": row["updated_by"] or "",
            "revision": int(row["revision"] or 1),
        }

    def sub_detail(row, project):
        columns = columns_of(project)
        params = params_of(project)
        data, overrides, fields = effective_of(row)
        editable = [c["name"] for c in columns if c.get("editable")]
        kf = key_fields(columns, fields)
        photo_rows = photos_of_sub(row["id"])
        photos = [photo_json(item) for item in photo_rows]
        track = load_json(row["track_json"], f"小班 id={row['id']} 的轨迹", [])
        filled = sum(1 for name in editable if str(fields.get(name, "")).strip() != "")
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "project_filename": project["filename"],
            "source_row": row["source_row"],
            "uid": row["uid"] or str(row["id"]),
            "natural_key": row["natural_key"],
            "id_column": project["id_column"] or "小班号",
            "fid_auto": bool(project["fid_auto"]),
            "fields": fields,
            "base_fields": {name: data.get(name) for name in editable},
            "overrides": overrides,
            "key_fields": kf,
            "columns": columns,
            "editable_columns": [c for c in columns if c.get("editable")],
            "filled_count": filled,
            "editable_total": len(editable),
            "has_survey": bool(overrides),
            "params": params,
            "photos": photos,
            "photo_count": len(photos),
            "photo_cos_count": sum(1 for p in photos if p["cos_ok"]),
            "track": track,
            "track_points": len(track),
            "track_distance": haversine_distance(track),
            "track_updated_at": row["track_updated_at"] or "",
            "updated_at": row["updated_at"] or "",
            "updated_by": row["updated_by"] or "",
            "revision": int(row["revision"] or 1),
        }

    def get_project(project_id, active_only=True):
        sql = "SELECT * FROM projects WHERE id = ?"
        if active_only:
            sql += " AND COALESCE(is_active, 1) = 1"
        row = get_db().execute(sql, (project_id,)).fetchone()
        if row is None:
            raise WorkbookError("项目不存在")
        return row

    def get_sub(sub_id, active_only=True):
        sql = ("SELECT s.*, p.filename AS project_filename FROM subcompartments s "
               "JOIN projects p ON p.id = s.project_id WHERE s.id = ?")
        if active_only:
            sql += " AND COALESCE(p.is_active, 1) = 1"
        row = get_db().execute(sql, (sub_id,)).fetchone()
        if row is None:
            raise WorkbookError("小班不存在")
        project = get_project(row["project_id"], active_only)
        return row, project

    def bump_project(db, project_id):
        db.execute(
            "UPDATE projects SET revision = COALESCE(revision, 1) + 1 WHERE id = ?",
            (project_id,),
        )

    def bump_sub(db, sub_id):
        db.execute(
            "UPDATE subcompartments SET revision = COALESCE(revision, 1) + 1 WHERE id = ?",
            (sub_id,),
        )

    # ── 项目导入 / 覆盖更新 ──────────────────────────────────
    def insert_project(filename, stored_name, parsed, uploader):
        project_id = uuid.uuid4().hex
        db = get_db()
        with db:
            db.execute(
                "INSERT INTO projects (id, filename, stored_path, columns_json, params_json,"
                " uploaded_at, uploader, is_active, revision, id_column, fid_auto)"
                " VALUES (?,?,?,?,?,?,?,1,1,?,?)",
                (project_id, filename, stored_name,
                 json.dumps(parsed["columns"], ensure_ascii=False),
                 json.dumps(parsed["params"], ensure_ascii=False),
                 now_iso(), uploader, parsed["id_column"], 1 if parsed["fid_auto"] else 0),
            )
            for index, record in enumerate(parsed["records"], start=1):
                if parsed["fid_auto"]:
                    uid = str(index)
                else:
                    uid = record["uid"] or str(index)
                db.execute(
                    "INSERT INTO subcompartments (project_id, source_row, uid, natural_key,"
                    " data_json, survey_json, track_json) VALUES (?,?,?,?,?, '{}', '[]')",
                    (project_id, record["source_row"], uid, record["match_key"],
                     json.dumps(record["data"], ensure_ascii=False)),
                )
        return project_id

    def backup_project(project, rows):
        name = f"{project['id']}_{datetime.now().strftime('%Y%m%d%H%M%S')}.json"
        db = get_db()
        photos = db.execute(
            "SELECT * FROM photos WHERE project_id = ?", (project["id"],)
        ).fetchall()
        payload = {
            "project": {key: project[key] for key in project.keys()},
            "subcompartments": [{key: row[key] for key in row.keys()} for row in rows],
            "photos": [{key: photo[key] for key in photo.keys()} for photo in photos],
        }
        Path(app.config["BACKUP_DIR"], name).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return name

    def plan_merge(project, parsed):
        """→ (preview, matches, adds, old_rows, old_index)。"""
        db = get_db()
        old_rows = db.execute(
            "SELECT * FROM subcompartments WHERE project_id = ? ORDER BY source_row",
            (project["id"],),
        ).fetchall()
        old_index = {}
        old_labels = {}
        for row in old_rows:
            data = load_json(row["data_json"], f"小班 id={row['id']} 的原始行数据", {})
            if parsed["fid_auto"]:
                key = row["natural_key"] or uid_text(_number_value(data))
            else:
                key = row["uid"]
            if key:
                old_index.setdefault(key, row)
                old_labels[key] = row["uid"] or key
        new_keys = []
        for record in parsed["records"]:
            key = record["match_key"] if parsed["fid_auto"] else record["uid"]
            new_keys.append((key, record))
        new_set = {key for key, _rec in new_keys}
        matched = [key for key, _rec in new_keys if key in old_index]
        added = [key for key, _rec in new_keys if key not in old_index]
        kept = [key for key in old_index if key not in new_set]
        preview = {
            "id_column": parsed["id_column"],
            "fid_auto": bool(parsed["fid_auto"]),
            "match_by": "小班号" if parsed["fid_auto"] else parsed["id_column"],
            "matched": len(matched),
            "added": len(added),
            "kept_old": len(kept),
            "old_total": len(old_rows),
            "new_total": len(new_keys),
            "added_labels": [str(key) for key in added][:10],
            "kept_labels": [str(key) for key in sorted(kept)][:10],
        }
        return preview, old_rows, old_index, new_keys

    _number_headers_cache = {}

    def _number_value(data):
        for key, value in (data or {}).items():
            norm = re.sub(r"\s+", "", str(key))
            if norm == "小班号":
                return value
        return ""

    def apply_merge(project, parsed, filename, stored_name):
        db = get_db()
        preview, old_rows, old_index, new_keys = plan_merge(project, parsed)
        next_row = max([row["source_row"] for row in old_rows], default=0)
        numeric_uids = []
        for row in old_rows:
            try:
                numeric_uids.append(int(str(row["uid"])))
            except (TypeError, ValueError):
                continue
        next_uid = (max(numeric_uids) + 1) if numeric_uids else 1
        with db:
            for key, record in new_keys:
                old = old_index.get(key)
                data_json = json.dumps(record["data"], ensure_ascii=False)
                natural = record["match_key"]
                if old is not None:
                    if parsed["fid_auto"]:
                        uid = old["uid"] or str(next_uid)
                        if not old["uid"]:
                            next_uid += 1
                    else:
                        uid = record["uid"]
                    db.execute(
                        "UPDATE subcompartments SET uid = ?, natural_key = ?, data_json = ?"
                        " WHERE id = ?",
                        (uid, natural, data_json, old["id"]),
                    )
                else:
                    if parsed["fid_auto"]:
                        uid = str(next_uid)
                        next_uid += 1
                    else:
                        uid = record["uid"]
                    next_row += 1
                    db.execute(
                        "INSERT INTO subcompartments (project_id, source_row, uid, natural_key,"
                        " data_json, survey_json, track_json) VALUES (?,?,?,?,?, '{}', '[]')",
                        (project["id"], next_row, uid, natural, data_json),
                    )
            db.execute(
                "UPDATE projects SET filename=?, stored_path=?, columns_json=?, params_json=?,"
                " uploaded_at=?, id_column=?, fid_auto=?, revision = COALESCE(revision, 1) + 1"
                " WHERE id=?",
                (filename, stored_name,
                 json.dumps(parsed["columns"], ensure_ascii=False),
                 json.dumps(parsed["params"], ensure_ascii=False),
                 now_iso(), parsed["id_column"], 1 if parsed["fid_auto"] else 0, project["id"]),
            )
        return preview

    def seed_default():
        db = get_db()
        if db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] > 0:
            return
        seed_path = Path(str(app.config.get("SEED_XLSX") or ""))
        if not str(seed_path) or not seed_path.is_file():
            return
        stored_file = None
        try:
            # 2 个 gunicorn worker 同时启动会并发进这里：BEGIN IMMEDIATE 抢写锁后再复核，
            # 否则会各导入一遍同一个种子（线上实测重复建出 2 个同名「工作簿1.xlsx」项目）。
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] > 0:
                db.rollback()
                return
            blob = seed_path.read_bytes()
            parsed = parse_blob(seed_path.name, blob)
            ext = seed_path.suffix.lower()
            stored_name = f"{uuid.uuid4().hex}{ext}"
            stored_file = Path(app.config["UPLOAD_DIR"]) / stored_name
            stored_file.write_bytes(blob)
            project_id = insert_project(seed_path.name, stored_name, parsed, "系统初始化")
            log_audit("project.seed", user={"username": "系统初始化", "role": "system"},
                      project_id=project_id, target=seed_path.name,
                      detail={"subcompartments": len(parsed["records"]),
                              "id_column": parsed["id_column"], "fid_auto": parsed["fid_auto"]})
        except Exception as exc:  # 种子失败不能拖垮启动
            try:
                db.rollback()
            except sqlite3.Error:
                pass
            if stored_file is not None:
                stored_file.unlink(missing_ok=True)
            app.logger.warning("初始化示例项目失败：%s", exc)

    with app.app_context():
        seed_default()

    # ── COS 上传 ────────────────────────────────────────────
    def storage_settings():
        return cloud_sync.load_settings(get_db())

    def push_photo_cos(photo_id):
        """尝试把一张本地照片推到 COS，更新状态并返回最新 photo row。"""
        db = get_db()
        photo = db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if photo is None:
            return None
        settings = storage_settings()
        if settings.get("cos_enabled") != "1":
            if photo["cos_state"] != "cos_ok":
                with db:
                    db.execute("UPDATE photos SET cos_state='local', cos_error='' WHERE id=?", (photo_id,))
            return db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        ok, missing = cloud_sync.ready(settings)
        if not ok:
            labels = "、".join(cloud_sync.LABELS.get(m, m) for m in missing)
            with db:
                db.execute(
                    "UPDATE photos SET cos_state='cos_failed', cos_error=? WHERE id=?",
                    (f"COS 配置不完整：缺 {labels}", photo_id),
                )
            return db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        local = Path(app.config["PHOTO_DIR"]) / photo["stored_path"]
        if not local.is_file():
            with db:
                db.execute(
                    "UPDATE photos SET cos_state='cos_failed', cos_error=? WHERE id=?",
                    ("本地照片文件丢失，无法上云", photo_id),
                )
            return db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        try:
            key = cloud_sync.cos_key(settings, photo["subdir"], photo["filename"])
            cloud_sync.put_cos(settings, key, local.read_bytes(), mime="image/jpeg")
            with db:
                db.execute(
                    "UPDATE photos SET cos_state='cos_ok', cos_key=?, cos_error='',"
                    " cos_uploaded_at=?, retry_count=retry_count+1 WHERE id=?",
                    (key, now_iso(), photo_id),
                )
        except cloud_sync.SyncError as exc:
            with db:
                db.execute(
                    "UPDATE photos SET cos_state='cos_failed', cos_error=?,"
                    " retry_count=retry_count+1 WHERE id=?",
                    (str(exc)[:500], photo_id),
                )
        return db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()

    # ── 页面 ────────────────────────────────────────────────
    @bp.get("/")
    @auth.login_required
    def index():
        return render_template("index.html", base=prefix, asset_version=ASSET_VERSION)

    @bp.get("/admin/")
    @auth.admin_required
    def admin_page():
        user = auth.current_user()
        return render_template("admin.html", base=prefix, user=user["username"],
                               is_admin=auth.is_admin(user), asset_version=ASSET_VERSION)

    @bp.get("/api/me")
    def api_me():
        user = auth.current_user()
        if user is None:
            return jsonify(user=None, login_url=auth.login_url())
        return jsonify(user=user["username"], display_name=user["display_name"],
                       role=user["role"], is_admin=bool(user["is_admin"]),
                       login_url=auth.login_url(), logout_url=auth.logout_url(),
                       app_name=APP_NAME, version=ASSET_VERSION)

    @bp.post("/api/logout")
    def api_logout():
        return jsonify(ok=True, logout_url=auth.logout_url())

    @bp.post("/api/login")
    def api_login_gone():
        return jsonify(error="登录已统一到森林门户，请重开应用或点「去登录」",
                       login_url=auth.login_url()), 410

    @bp.get("/admin/api/users")
    @bp.post("/admin/api/users")
    def admin_users_gone():
        return jsonify(error="账号已统一到森林门户，请在门户后台管理"), 410

    # ── App 接口 ────────────────────────────────────────────
    @bp.get("/api/projects")
    @auth.login_required
    def projects():
        rows = get_db().execute(
            "SELECT * FROM projects WHERE COALESCE(is_active, 1)=1 ORDER BY uploaded_at DESC"
        ).fetchall()
        return jsonify({"projects": [project_json(row) for row in rows]})

    @bp.post("/api/projects")
    @auth.login_required
    def upload_gone():
        return jsonify(error="上传已迁移到管理员后台 /admin/，请让管理员操作"), 403

    def project_detail_payload(project):
        db = get_db()
        rows = db.execute(
            "SELECT * FROM subcompartments WHERE project_id = ? ORDER BY source_row",
            (project["id"],),
        ).fetchall()
        photo_counts = dict(db.execute(
            "SELECT subcompartment_id, COUNT(*) FROM photos WHERE project_id = ?"
            " GROUP BY subcompartment_id", (project["id"],)).fetchall())
        cos_counts = dict(db.execute(
            "SELECT subcompartment_id, COUNT(*) FROM photos WHERE project_id = ?"
            " AND cos_state = 'cos_ok' GROUP BY subcompartment_id", (project["id"],)).fetchall())
        result = project_json(project)
        result["subcompartments"] = [
            sub_summary(row, project, photo_counts.get(row["id"], 0), cos_counts.get(row["id"], 0))
            for row in rows
        ]
        return result, rows

    @bp.get("/api/projects/<project_id>")
    @auth.login_required
    def project_detail(project_id):
        project = get_project(project_id)
        result, _rows = project_detail_payload(project)
        return jsonify(result)

    @bp.get("/api/subcompartments/<int:sub_id>")
    @auth.login_required
    def subcompartment_detail(sub_id):
        row, project = get_sub(sub_id)
        return jsonify(sub_detail(row, project))

    @bp.put("/api/subcompartments/<int:sub_id>/survey")
    @auth.login_required
    def save_survey(sub_id):
        user = auth.current_user()
        row, project = get_sub(sub_id)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("fields"), dict):
            raise WorkbookError("请求体应为 {\"fields\": {表头: 值}}")
        raw_fields = payload["fields"]
        columns = columns_of(project)
        editable = {c["name"]: c for c in columns if c.get("editable")}
        unknown = [name for name in raw_fields if name not in editable]
        if unknown:
            raise WorkbookError(
                f"不可录入的字段：{'、'.join(unknown)}；可录入字段（小班号之后）：{'、'.join(editable)}"
            )
        old_overrides = load_json(row["survey_json"], f"小班 id={row['id']} 的录入数据", {})
        new_overrides = dict(old_overrides) if isinstance(old_overrides, dict) else {}
        changed = []
        for name, raw_value in raw_fields.items():
            meta = editable[name]
            label = f"「{name}」"
            cleaned = validate_field(meta, raw_value, label)
            if cleaned == "":
                if name in new_overrides:
                    del new_overrides[name]
                    changed.append(name)
            else:
                if new_overrides.get(name) != cleaned:
                    changed.append(name)
                new_overrides[name] = cleaned
        new_revision = int(row["revision"] or 1) + 1
        fields_json = json.dumps(new_overrides, ensure_ascii=False)
        db = get_db()
        with db:
            db.execute(
                "UPDATE subcompartments SET survey_json=?, revision=?, updated_at=?, updated_by=?"
                " WHERE id=?",
                (fields_json, new_revision, now_iso(), user["username"], sub_id),
            )
            bump_project(db, row["project_id"])
        fresh = db.execute("SELECT * FROM subcompartments WHERE id = ?", (sub_id,)).fetchone()
        detail = sub_detail(fresh, project)
        detail["project_revision"] = int(
            db.execute("SELECT revision FROM projects WHERE id=?", (row["project_id"],)).fetchone()[0]
        )
        log_audit(
            "survey.save", user=user, project_id=row["project_id"], sub_id=sub_id,
            target=f"{detail['uid']} / {detail['natural_key']}",
            detail={"changed": changed, "overridden": len(new_overrides),
                    "filled": detail["filled_count"]},
        )
        return jsonify(detail)

    @bp.post("/api/subcompartments/<int:sub_id>/photos")
    @auth.login_required
    def upload_photo(sub_id):
        user = auth.current_user()
        row, project = get_sub(sub_id)
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            raise WorkbookError("请用相机拍照后上传（缺少 file）")
        content = upload.read()
        if not content.startswith(b"\xff\xd8\xff"):
            raise WorkbookError("只接受压缩后的 JPEG 照片")
        if len(content) > MAX_PHOTO_BYTES:
            raise WorkbookError(f"压缩后照片不能超过 {MAX_PHOTO_BYTES // 1024 // 1024}MB")
        try:
            ts = float(request.form.get("ts") or "")
        except ValueError:
            ts = None
        moment = None
        if ts is not None:
            try:
                seconds = ts / 1000.0 if ts > 1e11 else ts
                moment = datetime.fromtimestamp(seconds)
            except (OverflowError, OSError, ValueError):
                moment = None
        moment = moment or datetime.now()
        columns = columns_of(project)
        _data, _ov, fields = effective_of(row)
        kf = key_fields(columns, fields)
        subdir, base_name = _photo_names.names_for(params_of(project), kf, moment)
        filename = f"{base_name}.jpg"
        db = get_db()
        existing = {r[0] for r in db.execute(
            "SELECT filename FROM photos WHERE project_id = ? AND subdir = ?",
            (row["project_id"], subdir),
        ).fetchall()}
        if filename in existing:
            n = 2
            while f"{base_name}_{n}.jpg" in existing:
                n += 1
            filename = f"{base_name}_{n}.jpg"
        stored_rel = f"{row['project_id']}/{sub_id}/{uuid.uuid4().hex}.jpg"
        local = Path(app.config["PHOTO_DIR"]) / stored_rel
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(content)

        def parse_float(name):
            try:
                value = request.form.get(name)
                return float(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        def parse_int(name):
            try:
                value = request.form.get(name)
                return int(float(value)) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        original_size = parse_int("original_size")
        original_size = original_size if original_size and original_size > 0 else len(content)
        lat, lng = parse_float("lat"), parse_float("lng")
        if lat is not None and not (-90 <= lat <= 90):
            lat = None
        if lng is not None and not (-180 <= lng <= 180):
            lng = None

        def insert_photo():
            with db:
                return db.execute(
                    "INSERT INTO photos (subcompartment_id, project_id, filename, subdir,"
                    " stored_path, size, original_size, width, height, lat, lng, accuracy,"
                    " taken_at, created_at, uploaded_by, cos_state) VALUES"
                    " (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'local')",
                    (sub_id, row["project_id"], filename, subdir, stored_rel, len(content),
                     original_size, parse_int("width"), parse_int("height"), lat, lng,
                     parse_float("accuracy"), moment.isoformat(timespec="seconds"),
                     now_iso(), user["username"]),
                )

        cursor = discard_on_error(local, insert_photo)
        photo_id = cursor.lastrowid
        fresh = push_photo_cos(photo_id)
        photo = db.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        log_audit(
            "photo.upload", user=user, project_id=row["project_id"], sub_id=sub_id,
            target=f"{row['uid']} / {row['natural_key']}",
            detail={"photo_id": photo_id, "filename": filename, "size": len(content),
                    "cos_state": fresh["cos_state"], "cos_key": fresh["cos_key"],
                    "cos_error": fresh["cos_error"]},
        )
        return jsonify({
            "photo": photo_json(fresh),
            "filename": filename,
            "subdir": subdir,
            "cos_state": fresh["cos_state"],
            "cos_error": fresh["cos_error"] or "",
            "revision": int(row["revision"] or 1),
        }), 201

    @bp.put("/api/subcompartments/<int:sub_id>/track")
    @auth.login_required
    def save_track(sub_id):
        user = auth.current_user()
        row, project = get_sub(sub_id)
        payload = request.get_json(silent=True)
        points = payload.get("points") if isinstance(payload, dict) else None
        if not isinstance(points, list) or len(points) > 20000:
            raise WorkbookError("轨迹点格式不正确或超过 20000 点")
        cleaned = []
        for index, point in enumerate(points, start=1):
            if not isinstance(point, dict):
                raise WorkbookError(f"第 {index} 个轨迹点格式不正确")
            try:
                lat, lng = float(point["lat"]), float(point["lng"])
                timestamp = float(point["timestamp"])
            except (KeyError, TypeError, ValueError) as exc:
                raise WorkbookError(f"第 {index} 个轨迹点缺少有效坐标或时间") from exc
            if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not math.isfinite(timestamp):
                raise WorkbookError(f"第 {index} 个轨迹点坐标或时间超出范围")
            accuracy = point.get("accuracy")
            if accuracy not in (None, ""):
                try:
                    accuracy = float(accuracy)
                except (TypeError, ValueError):
                    accuracy = None
            else:
                accuracy = None
            cleaned.append({"lat": lat, "lng": lng, "timestamp": timestamp, "accuracy": accuracy})
        distance = haversine_distance(cleaned)
        new_revision = int(row["revision"] or 1) + 1
        updated_at = now_iso()
        db = get_db()
        with db:
            db.execute(
                "UPDATE subcompartments SET track_json=?, track_updated_at=?, revision=?,"
                " updated_at=?, updated_by=? WHERE id=?",
                (json.dumps(cleaned, ensure_ascii=False), updated_at, new_revision,
                 updated_at, user["username"], sub_id),
            )
            bump_project(db, row["project_id"])
        log_audit(
            "track.save", user=user, project_id=row["project_id"], sub_id=sub_id,
            target=f"{row['uid']} / {row['natural_key']}",
            detail={"points": len(cleaned), "distance": round(distance, 2)},
        )
        return jsonify({
            "points": cleaned, "distance": distance, "track_points": len(cleaned),
            "track_updated_at": updated_at, "revision": new_revision,
            "updated_at": updated_at, "updated_by": user["username"],
        })

    @bp.get("/api/subcompartments/<int:sub_id>/track.gpx")
    @auth.login_required
    def export_track(sub_id):
        row, _project = get_sub(sub_id)
        points = load_json(row["track_json"], f"小班 id={row['id']} 的轨迹", [])
        if not points:
            raise WorkbookError("暂无轨迹可导出")
        gpx = Element("gpx", {
            "version": "1.1", "creator": APP_NAME,
            "xmlns": "http://www.topografix.com/GPX/1/1",
        })
        trk = SubElement(gpx, "trk")
        SubElement(trk, "name").text = f"轨迹_{row['natural_key'] or row['uid']}"
        segment = SubElement(trk, "trkseg")
        for point in points:
            node = SubElement(segment, "trkpt", {
                "lat": str(point["lat"]), "lon": str(point["lng"])})
            taken = datetime.fromtimestamp(float(point["timestamp"]) / 1000, timezone.utc)
            SubElement(node, "time").text = taken.isoformat().replace("+00:00", "Z")
        xml = tostring(gpx, encoding="utf-8", xml_declaration=True)
        return Response(xml, mimetype="application/gpx+xml", headers={
            "Content-Disposition": f"attachment; filename=track_{sub_id}.gpx"})

    @bp.get("/photos/<int:photo_id>")
    @auth.login_required
    def photo_file(photo_id):
        photo = get_db().execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if photo is None:
            raise WorkbookError("照片不存在")
        local = Path(app.config["PHOTO_DIR"]) / photo["stored_path"]
        if local.is_file():
            return send_file(local, mimetype="image/jpeg")
        if photo["cos_state"] == "cos_ok" and photo["cos_key"]:
            try:
                return redirect(cloud_sync.signed_url(storage_settings(), photo["cos_key"]))
            except cloud_sync.SyncError as exc:
                raise WorkbookError(f"本地照片已清理且 COS 取链失败：{exc}") from exc
        raise WorkbookError("照片文件不存在")

    # ── 导出（Excel / SHP）──────────────────────────────────
    def collect_records(project):
        db = get_db()
        rows = db.execute(
            "SELECT * FROM subcompartments WHERE project_id = ? ORDER BY source_row",
            (project["id"],),
        ).fetchall()
        columns = columns_of(project)
        records = []
        for row in rows:
            _data, overrides, fields = effective_of(row)
            track = load_json(row["track_json"], f"小班 id={row['id']} 的轨迹", [])
            photos = db.execute(
                "SELECT * FROM photos WHERE subcompartment_id = ? ORDER BY id", (row["id"],)
            ).fetchall()
            records.append({
                "id": row["id"], "uid": row["uid"] or str(row["id"]),
                "natural_key": row["natural_key"], "fields": fields,
                "overrides": overrides, "key_fields": key_fields(columns, fields),
                "track": track, "track_distance": haversine_distance(track),
                "track_updated_at": row["track_updated_at"] or "",
                "photos": [photo_json(p) for p in photos],
                "photo_rows": [{"lat": p["lat"], "lng": p["lng"], "taken_at": p["taken_at"]} for p in photos],
                "photo_count": len(photos),
                "updated_at": row["updated_at"] or "",
                "updated_by": row["updated_by"] or "",
            })
        return records, columns

    def build_xlsx_response(project):
        records, columns = collect_records(project)
        xlsx_rows = []
        for item in records:
            xlsx_rows.append({
                **item,
                "track_points": len(item["track"]),
            })
        stream = _export.build_project_workbook(project["filename"], columns, xlsx_rows)
        stem = Path(project["filename"]).stem or "林地外业调查"
        name = f"{stem}_外业调查数据_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        log_audit("project.export_xlsx", project_id=project["id"], target=project["filename"],
                  detail={"rows": len(xlsx_rows)})
        return send_file(
            stream, as_attachment=True, download_name=name,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @bp.get("/api/projects/<project_id>/export.xlsx")
    @auth.login_required
    def project_export(project_id):
        return build_xlsx_response(get_project(project_id))

    def build_shp_response(project):
        records, _columns = collect_records(project)
        for item in records:
            item["photos"] = item["photo_rows"]
        payload, stats = _shp.build_shp_zip(project["filename"], records)
        stem = Path(project["filename"]).stem or "林地外业调查"
        name = f"{stem}_shp_{datetime.now().strftime('%Y%m%d_%H%M')}.zip"
        log_audit("project.export_shp", project_id=project["id"], target=project["filename"],
                  detail=stats)
        return send_file(io.BytesIO(payload), as_attachment=True, download_name=name,
                         mimetype="application/zip")

    @bp.get("/api/projects/<project_id>/export.shp.zip")
    @auth.login_required
    def project_export_shp(project_id):
        return build_shp_response(get_project(project_id))

    # ── 管理员后台 ──────────────────────────────────────────
    def parse_upload(upload):
        if upload is None or not upload.filename:
            raise WorkbookError("请选择要上传的 Excel 文件")
        filename = Path(upload.filename).name
        if Path(filename).suffix.lower() not in (".xlsx", ".xlsm"):
            raise WorkbookError("仅支持 .xlsx 或 .xlsm 文件")
        blob = upload.read()
        if not blob:
            raise WorkbookError("文件为空")
        if len(blob) > 30 * 1024 * 1024:
            raise WorkbookError("Excel 文件不能超过 30MB")
        return filename, blob

    def store_blob(filename, blob):
        ext = Path(filename).suffix.lower()
        stored_name = f"{uuid.uuid4().hex}{ext}"
        path = Path(app.config["UPLOAD_DIR"]) / stored_name
        path.write_bytes(blob)
        return stored_name, path

    @bp.get("/admin/api/projects")
    @auth.admin_required
    def admin_projects():
        user = auth.current_user()
        rows = get_db().execute(
            "SELECT * FROM projects ORDER BY COALESCE(is_active, 1) DESC, uploaded_at DESC"
        ).fetchall()
        return jsonify(projects=[{
            **project_json(row),
            "can_overwrite": auth.can_overwrite(user, row["uploader"]),
        } for row in rows])

    @bp.post("/admin/api/projects")
    @auth.admin_required
    def admin_upload():
        filename, blob = parse_upload(request.files.get("file"))
        parsed = parse_blob(filename, blob)
        stored_name, stored_path = store_blob(filename, blob)
        user = auth.current_user()
        project_id = discard_on_error(
            stored_path, lambda: insert_project(filename, stored_name, parsed, user["username"]))
        row = get_db().execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        log_audit("project.upload", user=user, project_id=project_id, target=filename,
                  detail={"subcompartments": len(parsed["records"]),
                          "id_column": parsed["id_column"], "fid_auto": parsed["fid_auto"]})
        return jsonify(ok=True, project=project_json(row)), 201

    @bp.post("/admin/api/projects/<project_id>/archive")
    @auth.admin_required
    def admin_archive(project_id):
        db = get_db()
        project = get_project(project_id, active_only=False)
        confirm = (request.form.get("confirm") or "").strip()
        if confirm != project["filename"]:
            return jsonify(error="确认名称不一致：请照原样输入要隐藏的项目文件名"), 400
        with db:
            db.execute(
                "UPDATE projects SET is_active=0, revision = COALESCE(revision, 1) + 1"
                " WHERE id=?", (project_id,))
        row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        log_audit("project.archive", project_id=project_id, target=project["filename"],
                  detail={"is_active": 0})
        return jsonify(ok=True, project=project_json(row))

    @bp.post("/admin/api/projects/<project_id>/restore")
    @auth.admin_required
    def admin_restore(project_id):
        db = get_db()
        project = get_project(project_id, active_only=False)
        with db:
            db.execute(
                "UPDATE projects SET is_active=1, revision = COALESCE(revision, 1) + 1"
                " WHERE id=?", (project_id,))
        row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        log_audit("project.restore", project_id=project_id, target=project["filename"],
                  detail={"is_active": 1})
        return jsonify(ok=True, project=project_json(row))

    @bp.post("/admin/api/projects/<project_id>/update")
    @auth.admin_required
    def admin_update(project_id):
        db = get_db()
        project = get_project(project_id, active_only=False)
        user = auth.current_user()
        if not auth.can_overwrite(user, project["uploader"]):
            return jsonify(error=(
                f"该项目由「{project['uploader'] or '未知'}」上传，"
                "只有上传人本人或管理员可以覆盖")), 403
        if not project["is_active"]:
            return jsonify(error="该项目已隐藏，请先在列表里恢复，再覆盖更新"), 400
        filename, blob = parse_upload(request.files.get("file"))
        parsed = parse_blob(filename, blob)
        preview, _old_rows, _old_index, _new_keys = plan_merge(project, parsed)
        if request.args.get("dry") == "1":
            return jsonify(ok=True, preview=preview)
        confirm = (request.form.get("confirm") or "").strip()
        if confirm != project["filename"]:
            return jsonify(error="确认名称不一致：请照原样输入当前项目文件名"), 400
        stored_name, stored_path = store_blob(filename, blob)
        old_rows = db.execute(
            "SELECT * FROM subcompartments WHERE project_id = ?", (project_id,)).fetchall()

        def merge():
            backup = backup_project(project, old_rows)
            applied = apply_merge(project, parsed, filename, stored_name)
            return backup, applied

        backup, applied = discard_on_error(stored_path, merge)
        old_path = Path(app.config["UPLOAD_DIR"]) / (project["stored_path"] or "")
        if old_path.is_file() and old_path.name != stored_name:
            old_path.unlink(missing_ok=True)
        row = db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        log_audit("project.update", user=user, project_id=project_id, target=filename,
                  detail={"backup": backup, "matched": applied["matched"],
                          "added": applied["added"], "kept_old": applied["kept_old"],
                          "match_by": applied["match_by"]})
        return jsonify(ok=True, preview=applied, project=project_json(row), backup=backup)

    @bp.get("/admin/api/projects/<project_id>/source")
    @auth.admin_required
    def admin_source(project_id):
        project = get_project(project_id, active_only=False)
        path = Path(app.config["UPLOAD_DIR"]) / (project["stored_path"] or "")
        if not path.is_file():
            raise WorkbookError("源文件已丢失")
        log_audit("project.source", project_id=project_id, target=project["filename"],
                  detail={"size": path.stat().st_size})
        return send_file(path, as_attachment=True, download_name=project["filename"])

    @bp.get("/admin/api/projects/<project_id>/export.xlsx")
    @auth.admin_required
    def admin_export_xlsx(project_id):
        return build_xlsx_response(get_project(project_id, active_only=False))

    @bp.get("/admin/api/projects/<project_id>/export.shp")
    @auth.admin_required
    def admin_export_shp(project_id):
        return build_shp_response(get_project(project_id, active_only=False))

    # ── 存储设置（COS）──────────────────────────────────────
    @bp.get("/admin/api/storage")
    @auth.admin_required
    def admin_storage_get():
        settings = storage_settings()
        return jsonify(storage=cloud_sync.masked(settings),
                       app_prefix=cloud_sync.APP_PREFIX,
                       sqlite=str(app.config["DATABASE"]),
                       photo_dir=str(app.config["PHOTO_DIR"]))

    @bp.post("/admin/api/storage")
    @auth.admin_required
    def admin_storage_set():
        data = request.get_json(silent=True) or {}
        incoming = data.get("settings") if isinstance(data, dict) else None
        if not isinstance(incoming, dict):
            return jsonify(error="请求体应为 {\"settings\": {...}}"), 400
        db = get_db()
        current = storage_settings()
        probe = dict(current)
        for key, raw in incoming.items():
            if key not in cloud_sync.EDITABLE:
                return jsonify(error=f"未知配置键：{key}"), 400
            value = "" if raw is None else str(raw).strip()
            if key in cloud_sync.SECRET_KEYS and not value:
                continue  # 留空 = 保持原值
            if key == "cos_enabled" and value not in ("0", "1"):
                return jsonify(error="cos_enabled 只能是 0 或 1"), 400
            if key == "cos_prefix":
                try:
                    value = cloud_sync.normalize_prefix(value)
                except cloud_sync.SyncError as exc:
                    return jsonify(error=str(exc)), 400
            probe[key] = value
        if probe.get("cos_enabled") == "1":
            ok, missing = cloud_sync.ready(probe)
            if not ok:
                labels = "、".join(cloud_sync.LABELS.get(m, m) for m in missing)
                return jsonify(error=f"开启失败，还缺这些配置：{labels}"), 400
        try:
            with db:
                for key, raw in incoming.items():
                    value = "" if raw is None else str(raw).strip()
                    if key in cloud_sync.SECRET_KEYS and not value:
                        continue
                    if key == "cos_prefix":
                        value = cloud_sync.normalize_prefix(value)
                    cloud_sync.save_setting(db, key, value)
        except cloud_sync.SyncError as exc:
            return jsonify(error=str(exc)), 400
        log_audit("storage.update", detail={"keys": sorted(incoming.keys()),
                                            "cos_enabled": probe.get("cos_enabled")})
        return jsonify(ok=True, storage=cloud_sync.masked(storage_settings()))

    @bp.get("/admin/api/photos")
    @auth.admin_required
    def admin_photos():
        db = get_db()
        limit = max(1, min(200, int(request.args.get("limit", 50) or 50)))
        state = (request.args.get("state") or "").strip()
        sql = (
            "SELECT ph.*, s.uid AS sub_uid, s.natural_key, p.filename AS project_filename"
            " FROM photos ph JOIN subcompartments s ON s.id = ph.subcompartment_id"
            " JOIN projects p ON p.id = ph.project_id"
        )
        params = []
        if state:
            sql += " WHERE ph.cos_state = ?"
            params.append(state)
        sql += " ORDER BY ph.id DESC LIMIT ?"
        params.append(limit)
        rows = db.execute(sql, params).fetchall()
        counts = {r["cos_state"]: r["n"] for r in db.execute(
            "SELECT cos_state, COUNT(*) AS n FROM photos GROUP BY cos_state").fetchall()}
        items = []
        for row in rows:
            local_ok = (Path(app.config["PHOTO_DIR"]) / row["stored_path"]).is_file()
            items.append({
                "id": row["id"], "project_id": row["project_id"],
                "project_filename": row["project_filename"],
                "sub_id": row["subcompartment_id"], "uid": row["sub_uid"],
                "natural_key": row["natural_key"], "filename": row["filename"],
                "subdir": row["subdir"], "size": row["size"],
                "created_at": row["created_at"], "uploaded_by": row["uploaded_by"],
                "cos_state": row["cos_state"], "cos_key": row["cos_key"],
                "cos_error": row["cos_error"], "retry_count": row["retry_count"],
                "local_ok": local_ok,
                "url": f"photos/{row['id']}",
            })
        return jsonify(photos=items, counts=counts)

    @bp.post("/admin/api/photos/<int:photo_id>/retry")
    @auth.admin_required
    def admin_photo_retry(photo_id):
        fresh = push_photo_cos(photo_id)
        if fresh is None:
            raise WorkbookError("照片不存在")
        log_audit("photo.cos_retry", target=photo_id,
                  detail={"cos_state": fresh["cos_state"], "cos_error": fresh["cos_error"]})
        return jsonify(ok=True, photo=photo_json(fresh))

    @bp.get("/admin/api/photos/<int:photo_id>/cos-url")
    @auth.admin_required
    def admin_photo_cos_url(photo_id):
        photo = get_db().execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if photo is None:
            raise WorkbookError("照片不存在")
        if photo["cos_state"] != "cos_ok" or not photo["cos_key"]:
            return jsonify(error="该照片尚未成功上传 COS"), 400
        try:
            url = cloud_sync.signed_url(storage_settings(), photo["cos_key"], ttl=600)
        except cloud_sync.SyncError as exc:
            return jsonify(error=f"生成签名链接失败：{exc}"), 400
        return redirect(url)

    @bp.get("/admin/api/audit-logs")
    @auth.admin_required
    def admin_audit_logs():
        try:
            limit = int(request.args.get("limit", 100))
        except (TypeError, ValueError):
            limit = 100
        logs = audit.query_logs(
            get_db(),
            limit=max(1, min(500, limit)),
            actor=(request.args.get("actor") or "").strip(),
            project_id=(request.args.get("project_id") or "").strip(),
            action=(request.args.get("action") or "").strip(),
        )
        return jsonify(logs=logs, limit=limit)

    # ── 错误处理与响应头 ─────────────────────────────────────
    @app.errorhandler(WorkbookError)
    def workbook_error(error):
        return jsonify({"error": str(error)}), 400

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return jsonify({"error": "上传文件不能超过 36MB"}), 413

    @app.after_request
    def no_cache_html(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        if (request.path or "").startswith("/static/") and request.args.get("v"):
            response.headers["Cache-Control"] = "public, max-age=604800"
        if prefix:
            response.delete_cookie("session", path=prefix, secure=True, samesite="Lax")
        return response

    app.register_blueprint(bp)
    return _EmptyPathFix(app)


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
