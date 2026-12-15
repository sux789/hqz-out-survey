# -*- coding: utf-8 -*-
"""腾讯云 COS 上传（服务器中转，纯标准库）。

与 hqz-supervision 同款 XML API v5 签名（cos_client.py），但**对象前缀按 App 隔离**：
本应用全部对象键固定落在 `out-survey/` 之下（cos_prefix 只允许 out-survey 或其子目录），
即使多个 App 共用一个桶，也不会互相覆盖/串目录（C10）。

settings 表存在本应用自己的 SQLite 里（instance/out_survey.sqlite3），与其它 App 不共享：
    cos_enabled      0/1
    cos_secret_id    SecretId
    cos_secret_key   SecretKey（不回显）
    cos_bucket       存储桶名（如 forest-1300000000）
    cos_region       地域，默认 ap-guangzhou
    cos_prefix       对象前缀，默认 out-survey（强制以 out-survey 开头）
"""
import re
import sys as _sys
import urllib.parse

if "outsurvey_cos_client" in _sys.modules:
    cos_client = _sys.modules["outsurvey_cos_client"]
else:  # 独立运行（测试/命令行）时回退到普通导入
    sys_path_ok = True
    import cos_client

APP_PREFIX = "out-survey"
DEFAULTS = {
    "cos_enabled": "0",
    "cos_secret_id": "",
    "cos_secret_key": "",
    "cos_bucket": "",
    "cos_region": "ap-guangzhou",
    "cos_prefix": APP_PREFIX,
}
SECRET_KEYS = {"cos_secret_key"}
EDITABLE = set(DEFAULTS)
LABELS = {
    "cos_secret_id": "SecretId",
    "cos_secret_key": "SecretKey",
    "cos_bucket": "存储桶 Bucket",
    "cos_region": "地域 Region",
}


class SyncError(Exception):
    """上传链路错误，message 可直接给后台/接口提示。"""


def normalize_prefix(value):
    """前缀规范化并强制 App 隔离：只允许 out-survey 或 out-survey/xxx。"""
    raw = (value or APP_PREFIX).strip().replace("\\", "/")
    parts = [part.strip() for part in raw.split("/") if part.strip()]
    if not parts or parts[0] != APP_PREFIX:
        raise SyncError(f"对象前缀必须以 {APP_PREFIX} 开头（各 App 上传目录隔离）")
    for part in parts:
        if part in (".", "..") or re.search(r"[\x00-\x1f]", part):
            raise SyncError("对象前缀包含非法路径段")
    return "/".join(parts)


def normalize_subdir(subdir):
    segs = []
    for part in (subdir or "").replace("\\", "/").split("/"):
        part = part.strip()
        if not part:
            continue
        if part in (".", "..") or re.search(r'[\x00-\x1f\\/:*?"<>|]', part):
            raise SyncError("照片子目录包含非法字符")
        segs.append(part)
    return "/".join(segs)


def cos_key(settings, subdir, filename):
    prefix = normalize_prefix((settings or {}).get("cos_prefix") or APP_PREFIX)
    sub = normalize_subdir(subdir)
    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        raise SyncError("照片文件名不合法")
    return f"{prefix}/{sub}/{name}" if sub else f"{prefix}/{name}"


def load_settings(db):
    rows = dict(db.execute("SELECT key, value FROM settings").fetchall())
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in rows.items() if k in DEFAULTS})
    return merged


def save_setting(db, key, value):
    if key not in EDITABLE:
        raise SyncError(f"未知配置键：{key}")
    db.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, "" if value is None else str(value)),
    )


def ready(settings):
    """→ (bool, 缺失键列表)。"""
    s = settings or {}
    missing = [key for key in ("cos_secret_id", "cos_secret_key", "cos_bucket", "cos_region")
               if not str(s.get(key) or "").strip()]
    return (not missing), missing


def masked(settings):
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (settings or {}).items() if k in DEFAULTS})
    out["has_secret_id"] = bool(str(out.get("cos_secret_id") or "").strip())
    out["has_secret_key"] = bool(str(out.get("cos_secret_key") or "").strip())
    out.pop("cos_secret_key", None)
    out["cos_prefix"] = out.get("cos_prefix") or APP_PREFIX
    ok, missing = ready(settings)
    out["ready"] = ok
    out["missing"] = missing
    out["missing_labels"] = [LABELS.get(k, k) for k in missing]
    return out


def get_client(settings):
    return cos_client.CosClient(
        settings.get("cos_secret_id"), settings.get("cos_secret_key"),
        settings.get("cos_bucket"), settings.get("cos_region"))


def put_cos(settings, key, data, mime="image/jpeg"):
    if not data:
        raise SyncError("上传内容为空")
    try:
        get_client(settings).put_bytes(key, data, mime=mime)
    except cos_client.CosError as exc:
        raise SyncError(str(exc)) from exc


def delete_cos(settings, key):
    try:
        get_client(settings).delete(key)
    except cos_client.CosError as exc:
        raise SyncError(str(exc)) from exc


def signed_url(settings, key, ttl=600):
    try:
        return get_client(settings).signed_url(key, ttl=ttl)
    except cos_client.CosError as exc:
        raise SyncError(str(exc)) from exc


def public_url(settings, key):
    """拼公开 URL（仅用于文档/调试，私有桶请用 signed_url）。"""
    bucket = (settings.get("cos_bucket") or "").strip()
    region = (settings.get("cos_region") or "ap-guangzhou").strip()
    return f"https://{bucket}.cos.{region}.myqcloud.com/{urllib.parse.quote(key, safe='/')}"
