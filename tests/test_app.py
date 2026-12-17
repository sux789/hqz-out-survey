# -*- coding: utf-8 -*-
"""林地外业调查 回归测试（unittest）。

覆盖：工作簿解析/字段映射、FID 自动生成与保留、录入校验、覆盖更新保留历史与照片轨迹、
照片上传与本地/COS 状态机（mock put_cos）、轨迹上传/GPX、Excel/SHP 导出、权限、种子导入。
"""
import io
import json
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from openpyxl import Workbook, load_workbook

import app as app_module
import cloud_sync
import photo_names
import shp_export
import workbook as workbook_module

ROOT = Path(__file__).resolve().parents[1]
DATA_XLSX = ROOT / "data" / "工作簿1.xlsx"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 120 + b"\xff\xd9"


def make_workbook_bytes(rows, params=None, header=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "data"
    headers = header or ["县(区)", "乡(镇、街道)", "村委会、社区", "村民小组", "小班号",
                         "现状地类", "起源", "立木类型", "优势树种（组）", "树种组成",
                         "龄组（产期）", "平均树高(m)", "平均胸径/地径(cm)", "郁闭度（盖度）",
                         "每公顷株数（株）", "每公顷蓄积(m3)"]
    ws.append(headers)
    for row in rows:
        ws.append([row.get(name) for name in headers])
    if params is not None:
        ps = wb.create_sheet("程序参数")
        ps.append(["key", "value", "类型", "默认值", "说明", "示例"])
        for key, value, kind in params:
            ps.append([key, value, kind, "", "", ""])
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()


class BaseCase(unittest.TestCase):
    prefix = ""

    def setUp(self):
        # 每个测试独立库/目录：测试之间不共享小班、照片与设置
        self.tmp = Path(tempfile.mkdtemp(prefix="outsurvey_test_"))
        self.app = app_module.create_app("", {
            "TESTING": True,
            "DATABASE": str(self.tmp / "test.sqlite3"),
            "UPLOAD_DIR": str(self.tmp / "uploads"),
            "PHOTO_DIR": str(self.tmp / "photos"),
            "BACKUP_DIR": str(self.tmp / "backups"),
            "SEED_XLSX": "",
            "LOCAL_DEV_USER": "测试员",
            "MAX_CONTENT_LENGTH": 36 * 1024 * 1024,
        })
        self.client = self.app.test_client()
        self.project_id = self.upload_default()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def upload_default(self):
        data = DATA_XLSX.read_bytes()
        res = self.client.post("/admin/api/projects", data={
            "file": (io.BytesIO(data), DATA_XLSX.name),
        }, content_type="multipart/form-data")
        assert res.status_code == 201, res.get_data(as_text=True)
        payload = res.get_json()
        return payload["project"]["id"]

    def project(self):
        res = self.client.get(f"/api/projects/{self.project_id}")
        self.assertEqual(res.status_code, 200)
        return res.get_json()

    def first_sub(self):
        return self.project()["subcompartments"][0]

    def detail(self, sub_id=None):
        sub_id = sub_id or self.first_sub()["id"]
        res = self.client.get(f"/api/subcompartments/{sub_id}")
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()


class WorkbookTests(unittest.TestCase):
    def test_parse_provided_workbook(self):
        parsed = workbook_module.parse_workbook(DATA_XLSX)
        self.assertEqual(len(parsed["records"]), 1)
        record = parsed["records"][0]
        self.assertEqual(record["source_row"], 2)
        self.assertEqual(record["match_key"], "xb-01")
        self.assertEqual(record["data"]["县(区)"], "aa")
        self.assertEqual(record["data"]["乡(镇、街道)"], "bb")
        self.assertEqual(record["data"]["村委会、社区"], "cc")
        self.assertEqual(record["data"]["村民小组"], "dd")
        self.assertEqual(record["data"]["小班号"], "xb-01")
        self.assertTrue(parsed["fid_auto"])
        self.assertEqual(parsed["id_column"], "FID")
        names = [c["name"] for c in parsed["columns"]]
        self.assertEqual(names, [
            "县(区)", "乡(镇、街道)", "村委会、社区", "村民小组", "小班号",
            "现状地类", "起源", "立木类型", "优势树种（组）", "树种组成",
            "龄组（产期）", "平均树高(m)", "平均胸径/地径(cm)", "郁闭度（盖度）",
            "每公顷株数（株）", "每公顷蓄积(m3)"])
        self.assertEqual([c["editable"] for c in parsed["columns"]],
                         [False] * 5 + [True] * 11)
        keys = [c["key"] for c in parsed["columns"]]
        self.assertEqual(keys[5:], ["land_type", "origin", "stand_type", "dominant_species",
                                    "composition", "age_group", "avg_height", "avg_dbh",
                                    "canopy", "per_ha_count", "per_ha_volume"])
        params = parsed["params"]
        self.assertEqual(params["项目名称"], "2026年度威信县中幼林抚育")
        self.assertEqual(params["功能"], ["拍照"])
        self.assertEqual(params["调查树种"], ["杉木", "柳杉", "其他阔叶"])
        self.assertEqual(params["轨迹采样间隔"], 5)
        self.assertEqual(params["唯一ID列"], "FID")
        pub = app_module.public_params(params)
        self.assertTrue(pub["has_track"])   # 本应用轨迹常开
        self.assertTrue(pub["has_photo"])
        self.assertEqual(params["目录"], "{{项目名称}}/{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}")
        self.assertEqual(params["相片文件名"], "{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}_样地{{样地号}}_{{时间}}")

    def test_param_sheet_first_rejected(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "程序参数"
        ws.append(["key", "value", "类型", "默认值", "说明", "示例"])
        ws.append(["功能", "拍照", "列表", "", "", ""])
        data = wb.create_sheet("data")
        data.append(["小班号"])
        data.append(["A-1"])
        path = Path(tempfile.mkdtemp()) / "bad.xlsx"
        wb.save(path)
        with self.assertRaises(workbook_module.WorkbookError) as ctx:
            workbook_module.parse_workbook(path)
        self.assertIn("第一个 sheet", str(ctx.exception))

    def test_duplicate_number_rejected_with_row(self):
        blob = make_workbook_bytes([{"小班号": "A-1", "县(区)": "x"},
                                    {"小班号": "A-1", "县(区)": "y"}])
        path = Path(tempfile.mkdtemp()) / "dup.xlsx"
        path.write_bytes(blob)
        with self.assertRaises(workbook_module.WorkbookError) as ctx:
            workbook_module.parse_workbook(path)
        self.assertIn("第", str(ctx.exception))
        self.assertIn("重复", str(ctx.exception))

    def test_unknown_id_column_rejected(self):
        blob = make_workbook_bytes([{"小班号": "A-1"}],
                                   params=[("唯一ID列", "不存在列", "列名")])
        path = Path(tempfile.mkdtemp()) / "badid.xlsx"
        path.write_bytes(blob)
        with self.assertRaises(workbook_module.WorkbookError) as ctx:
            workbook_module.parse_workbook(path)
        self.assertIn("唯一ID列", str(ctx.exception))
        self.assertIn("不在基础数据表头中", str(ctx.exception))

    def test_explicit_fid_column_used(self):
        headers = ["小班号", "FID", "现状地类"]
        blob = make_workbook_bytes([{"小班号": "A-1", "FID": "100", "现状地类": "乔木林地"}],
                                   params=[("唯一ID列", "FID", "列名")], header=headers)
        path = Path(tempfile.mkdtemp()) / "fid.xlsx"
        path.write_bytes(blob)
        parsed = workbook_module.parse_workbook(path)
        self.assertFalse(parsed["fid_auto"])
        self.assertEqual(parsed["records"][0]["uid"], "100")

    def test_composition_and_number_validation(self):
        rule = {"type": "composition", "max_len": 80}
        self.assertEqual(workbook_module.validate_field(rule, "7杉木3柳杉", "x"), "7杉木3柳杉")
        self.assertEqual(workbook_module.validate_field(rule, "杉木、柳杉", "x"), "杉木、柳杉")
        with self.assertRaises(workbook_module.WorkbookError):
            workbook_module.validate_field(rule, "7杉木2柳杉", "x")
        with self.assertRaises(workbook_module.WorkbookError):
            workbook_module.validate_field(rule, "7杉木xx", "x")
        num = {"type": "number", "min": 0, "max": 1, "decimals": 2}
        self.assertEqual(workbook_module.validate_field(num, "0.65", "x"), 0.65)
        self.assertEqual(workbook_module.validate_field(num, "0.666", "x"), 0.67)
        with self.assertRaises(workbook_module.WorkbookError):
            workbook_module.validate_field(num, "1.2", "x")
        integer = {"type": "integer", "min": 0, "max": 100, "decimals": None}
        self.assertEqual(workbook_module.validate_field(integer, "12", "x"), 12)
        with self.assertRaises(workbook_module.WorkbookError):
            workbook_module.validate_field(integer, "12.5", "x")

    def test_bad_existing_value_rejected_with_row(self):
        blob = make_workbook_bytes([{"小班号": "A-1", "郁闭度（盖度）": "5"}])
        path = Path(tempfile.mkdtemp()) / "badval.xlsx"
        path.write_bytes(blob)
        with self.assertRaises(workbook_module.WorkbookError) as ctx:
            workbook_module.parse_workbook(path)
        self.assertIn("第 2 行", str(ctx.exception))
        self.assertIn("郁闭度", str(ctx.exception))


class PhotoNameTests(unittest.TestCase):
    def test_names_and_watermark(self):
        params = {
            "项目名称": "2026年度威信县中幼林抚育",
            "目录": "{{项目名称}}/{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}",
            "相片文件名": "{{乡镇}}-{{村}}-{{林班号}}-{{小班号}}_样地{{样地号}}_{{时间}}",
            "水印内容": ["项目名称", "林班", "小班", "时间", "坐标"],
        }
        kf = {"county": "aa", "township": "bb", "village": "cc", "group": "dd", "number": "xb-01"}
        from datetime import datetime
        subdir, name = photo_names.names_for(params, kf, datetime(2026, 12, 15, 12, 30, 0))
        self.assertEqual(subdir, "2026年度威信县中幼林抚育/bb-cc-xb-01")
        self.assertEqual(name, "bb-cc-xb-01_样地_20261215_123000")
        ctx = photo_names.context(params, kf, datetime(2026, 12, 15, 12, 30, 0))
        lines = photo_names.watermark_lines(params, ctx, "24.1, 102.2")
        self.assertEqual(lines, ["2026年度威信县中幼林抚育", "小班：xb-01",
                                 "时间：2026-12-15 12:30:00", "坐标：24.1, 102.2"])

    def test_project_name_fallback(self):
        ctx = photo_names.context({}, {"number": "1"})
        self.assertEqual(ctx["项目名称"], "林地外业调查")


class CloudKeyTests(unittest.TestCase):
    def test_prefix_isolation(self):
        s = {"cos_prefix": "out-survey"}
        self.assertEqual(cloud_sync.cos_key(s, "dir/sub", "a.jpg"), "out-survey/dir/sub/a.jpg")
        with self.assertRaises(cloud_sync.SyncError):
            cloud_sync.normalize_prefix("supervision")
        with self.assertRaises(cloud_sync.SyncError):
            cloud_sync.normalize_prefix("../out-survey")
        self.assertEqual(cloud_sync.normalize_prefix("/out-survey/2026/"), "out-survey/2026")


class ApiTests(BaseCase):
    def test_project_initial_state(self):
        project = self.project()
        self.assertEqual(project["id_column"], "FID")
        self.assertTrue(project["fid_auto"])
        self.assertEqual(project["subcompartment_count"], 1)
        self.assertEqual(project["params"]["项目名称"], "2026年度威信县中幼林抚育")
        row = project["subcompartments"][0]
        self.assertEqual(row["uid"], "1")           # FID 自动生成
        self.assertEqual(row["natural_key"], "xb-01")
        self.assertEqual(row["fields"]["县(区)"], "aa")
        self.assertEqual(row["fields"]["小班号"], "xb-01")
        self.assertEqual(row["filled_count"], 0)
        self.assertEqual(row["editable_total"], 11)
        detail = self.detail(row["id"])
        self.assertEqual(detail["id_column"], "FID")
        self.assertEqual(detail["editable_total"], 11)
        self.assertEqual([c["key"] for c in detail["editable_columns"]], [
            "land_type", "origin", "stand_type", "dominant_species", "composition",
            "age_group", "avg_height", "avg_dbh", "canopy", "per_ha_count", "per_ha_volume"])

    def test_save_survey_and_validation(self):
        sub_id = self.first_sub()["id"]
        fields = {
            "现状地类": "乔木林地", "起源": "人工", "立木类型": "纯林",
            "优势树种（组）": "杉木", "树种组成": "8杉木2其他阔叶",
            "龄组（产期）": "中龄林", "平均树高(m)": "12.5",
            "平均胸径/地径(cm)": "14.2", "郁闭度（盖度）": "0.65",
            "每公顷株数（株）": "1800", "每公顷蓄积(m3)": "98.456",
        }
        res = self.client.put(f"/api/subcompartments/{sub_id}/survey", json={"fields": fields})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertEqual(data["filled_count"], 11)
        self.assertEqual(data["fields"]["平均树高(m)"], 12.5)
        self.assertEqual(data["fields"]["每公顷株数（株）"], 1800)
        self.assertEqual(data["fields"]["郁闭度（盖度）"], 0.65)
        self.assertEqual(data["fields"]["每公顷蓄积(m3)"], 98.456)
        self.assertEqual(data["overrides"]["现状地类"], "乔木林地")
        self.assertEqual(data["fields"]["县(区)"], "aa")   # 底表固定字段保留

        def put(fields_obj):
            return self.client.put(f"/api/subcompartments/{sub_id}/survey",
                                   json={"fields": fields_obj})
        bad = put({"郁闭度（盖度）": "1.5"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("郁闭度", bad.get_json()["error"])
        self.assertEqual(put({"树种组成": "7杉木2柳杉"}).status_code, 400)
        self.assertEqual(put({"平均树高(m)": "abc"}).status_code, 400)
        self.assertEqual(put({"每公顷株数（株）": "12.5"}).status_code, 400)
        self.assertEqual(put({"县(区)": "改县级"}).status_code, 400)
        self.assertEqual(put({"不存在": "x"}).status_code, 400)
        # 留空 = 清除录入值，回退底表（底表为空）
        res = self.client.put(f"/api/subcompartments/{sub_id}/survey",
                              json={"fields": {"现状地类": "", "树种组成": "10杉木"}})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertNotIn("现状地类", data["overrides"])
        self.assertEqual(data["fields"]["现状地类"], "")
        self.assertEqual(data["fields"]["树种组成"], "10杉木")

    def test_photo_upload_local_and_cos(self):
        sub_id = self.first_sub()["id"]
        res = self.client.post(f"/api/subcompartments/{sub_id}/photos", data={
            "file": (io.BytesIO(JPEG), "photo.jpg"),
            "ts": "1765771200000",  # 2025-12-15 12:00:00 +08? 仅校验命名含时间
            "lat": "24.12345", "lng": "102.54321", "original_size": "2000",
        }, content_type="multipart/form-data")
        self.assertEqual(res.status_code, 201, res.get_data(as_text=True))
        payload = res.get_json()
        photo = payload["photo"]
        self.assertEqual(photo["cos_state"], "local")
        self.assertTrue(photo["filename"].startswith("bb-cc-xb-01_样地_"))
        self.assertTrue(photo["filename"].endswith(".jpg"))
        self.assertEqual(photo["subdir"], "2026年度威信县中幼林抚育/bb-cc-xb-01")
        got = self.client.get(photo["url"])
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.data[:3], b"\xff\xd8\xff")
        self.assertEqual(self.detail(sub_id)["photo_count"], 1)

        # 开启 COS：缺配置报错
        bad = self.client.post("/admin/api/storage", json={"settings": {"cos_enabled": "1"}})
        self.assertEqual(bad.status_code, 400)
        # 前缀隔离：别的 App 前缀被拒
        bad = self.client.post("/admin/api/storage", json={"settings": {"cos_prefix": "supervision"}})
        self.assertEqual(bad.status_code, 400)
        stored = {}
        ok = self.client.post("/admin/api/storage", json={"settings": {
            "cos_enabled": "1", "cos_secret_id": "AKIDtest", "cos_secret_key": "sk-test-123",
            "cos_bucket": "forest-test-1250000000", "cos_region": "ap-guangzhou",
            "cos_prefix": "out-survey",
        }})
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        storage = ok.get_json()["storage"]
        self.assertTrue(storage["ready"])
        self.assertNotIn("cos_secret_key", storage)
        # 留空提交 secret 不覆盖
        keep = self.client.post("/admin/api/storage", json={"settings": {
            "cos_secret_key": "", "cos_bucket": "forest-test-1250000000"}})
        self.assertEqual(keep.status_code, 200)
        self.assertTrue(keep.get_json()["storage"]["has_secret_key"])

        calls = []
        def fake_put(settings, key, data, mime="image/jpeg"):
            calls.append((key, len(data), mime))
        with mock.patch.object(app_module.cloud_sync, "put_cos", side_effect=fake_put):
            res2 = self.client.post(f"/api/subcompartments/{sub_id}/photos", data={
                "file": (io.BytesIO(JPEG), "p2.jpg"), "ts": "1765771200000",
                "lat": "24.2", "lng": "102.6",
            }, content_type="multipart/form-data")
        self.assertEqual(res2.status_code, 201)
        photo2 = res2.get_json()["photo"]
        self.assertEqual(photo2["cos_state"], "cos_ok")
        self.assertEqual(calls[0][0], f"out-survey/{photo2['subdir']}/{photo2['filename']}")
        self.assertTrue(calls[0][0].startswith("out-survey/"))
        self.assertEqual(calls[0][2], "image/jpeg")

        # 失败路径 + 管理员重试
        with mock.patch.object(app_module.cloud_sync, "put_cos",
                               side_effect=app_module.cloud_sync.SyncError("模拟网络错误")):
            res3 = self.client.post(f"/api/subcompartments/{sub_id}/photos", data={
                "file": (io.BytesIO(JPEG), "p3.jpg"), "ts": "1765771200000",
            }, content_type="multipart/form-data")
        self.assertEqual(res3.status_code, 201)
        photo3 = res3.get_json()["photo"]
        self.assertEqual(photo3["cos_state"], "cos_failed")
        self.assertIn("模拟网络错误", photo3["cos_error"])
        with mock.patch.object(app_module.cloud_sync, "put_cos", side_effect=fake_put):
            retry = self.client.post(f"/admin/api/photos/{photo3['id']}/retry")
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.get_json()["photo"]["cos_state"], "cos_ok")
        photos = self.client.get("/admin/api/photos").get_json()
        self.assertEqual(photos["counts"].get("cos_ok"), 2)
        self.assertEqual(photos["counts"].get("local"), 1)

        # 非 JPEG 被拒
        bad = self.client.post(f"/api/subcompartments/{sub_id}/photos", data={
            "file": (io.BytesIO(b"not-a-jpeg"), "x.jpg"),
        }, content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)
        # 关闭 COS 后新照片回到 local
        self.client.post("/admin/api/storage", json={"settings": {"cos_enabled": "0"}})

    def test_track_upload_and_gpx(self):
        sub_id = self.first_sub()["id"]
        points = [
            {"lat": 24.1, "lng": 102.5, "timestamp": 1765771200000, "accuracy": 5},
            {"lat": 24.1005, "lng": 102.5005, "timestamp": 1765771205000, "accuracy": 4},
            {"lat": 24.101, "lng": 102.501, "timestamp": 1765771210000, "accuracy": 6},
        ]
        res = self.client.put(f"/api/subcompartments/{sub_id}/track", json={"points": points})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertEqual(len(data["points"]), 3)
        self.assertGreater(data["distance"], 100)
        self.assertEqual(self.detail(sub_id)["track_points"], 3)
        gpx = self.client.get(f"/api/subcompartments/{sub_id}/track.gpx")
        self.assertEqual(gpx.status_code, 200)
        self.assertIn(b"<trkpt", gpx.data)
        self.assertIn(b"track_", gpx.headers.get("Content-Disposition", "").encode())
        bad = self.client.put(f"/api/subcompartments/{sub_id}/track",
                              json={"points": [{"lat": 200, "lng": 0, "timestamp": 1}]})
        self.assertEqual(bad.status_code, 400)

    def test_exports_xlsx_and_shp(self):
        sub_id = self.first_sub()["id"]
        # 确保有轨迹与照片坐标
        self.client.put(f"/api/subcompartments/{sub_id}/track", json={"points": [
            {"lat": 24.10, "lng": 102.50, "timestamp": 1765771200000},
            {"lat": 24.11, "lng": 102.51, "timestamp": 1765771205000},
        ]})
        res = self.client.get(f"/api/projects/{self.project_id}/export.xlsx")
        self.assertEqual(res.status_code, 200)
        wb = load_workbook(io.BytesIO(res.data))
        self.assertEqual(wb.sheetnames[0], "林地外业调查")
        ws = wb[wb.sheetnames[0]]
        headers = [cell.value for cell in ws[1]]
        self.assertEqual(headers[0], "FID/唯一ID")
        self.assertIn("小班号", headers)
        self.assertEqual(ws.cell(2, 1).value, "1")
        self.assertEqual(ws.cell(2, headers.index("小班号") + 1).value, "xb-01")
        self.assertEqual(ws.cell(2, headers.index("轨迹点数") + 1).value, 2)
        self.assertIn("字段说明", wb.sheetnames)

        shp_res = self.client.get(f"/admin/api/projects/{self.project_id}/export.shp")
        self.assertEqual(shp_res.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(shp_res.data)) as zf:
            names = set(zf.namelist())
            for required in ("xiaoban_points.shp", "xiaoban_points.shx", "xiaoban_points.dbf",
                             "xiaoban_points.prj", "xiaoban_points.cpg",
                             "xiaoban_tracks.shp", "xiaoban_tracks.shx", "xiaoban_tracks.dbf",
                             "说明.txt"):
                self.assertIn(required, names)
            shp = zf.read("xiaoban_points.shp")
            self.assertEqual(int.from_bytes(shp[0:4], "big"), 9994)
            self.assertEqual(int.from_bytes(shp[28:32], "little"), 1000)
            self.assertEqual(int.from_bytes(shp[32:36], "little"), 1)  # Point
            content = shp[100:]
            rec_no, words = int.from_bytes(content[0:4], "big"), int.from_bytes(content[4:8], "big")
            self.assertEqual((rec_no, words), (1, 10))
            import struct
            x, y = struct.unpack("<2d", content[12:28])
            self.assertAlmostEqual(x, 102.505, places=5)
            self.assertAlmostEqual(y, 24.105, places=5)
            dbf = zf.read("xiaoban_points.dbf")
            self.assertEqual(dbf[0], 0x03)
            self.assertIn("UID".encode("ascii"), dbf[:200])
            txt = zf.read("说明.txt").decode("utf-8-sig")
            self.assertIn("x=经度", txt)
            self.assertIn("PJSH", txt)

    def test_overwrite_update_keeps_history(self):
        project = self.project()
        sub = project["subcompartments"][0]
        sub_id = sub["id"]
        # 先录入一些值 / 轨迹 / 照片
        self.client.put(f"/api/subcompartments/{sub_id}/survey", json={"fields": {
            "起源": "人工", "树种组成": "10杉木", "平均树高(m)": "11.5"}})
        self.client.put(f"/api/subcompartments/{sub_id}/track", json={"points": [
            {"lat": 24.2, "lng": 102.6, "timestamp": 1765771200000}]})
        upload = self.client.post(f"/api/subcompartments/{sub_id}/photos", data={
            "file": (io.BytesIO(JPEG), "p.jpg"), "ts": "1765771200000"},
            content_type="multipart/form-data")
        self.assertEqual(upload.status_code, 201)
        photo_id = upload.get_json()["photo"]["id"]

        header = ["县(区)", "乡(镇、街道)", "村委会、社区", "村民小组", "小班号",
                  "现状地类", "起源", "立木类型", "优势树种（组）", "树种组成",
                  "龄组（产期）", "平均树高(m)", "平均胸径/地径(cm)", "郁闭度（盖度）",
                  "每公顷株数（株）", "每公顷蓄积(m3)"]
        params = [("功能", "拍照", "列表"), ("项目名称", "2026年度威信县中幼林抚育", "文本"),
                  ("唯一ID列", "FID", "列名")]
        blob = make_workbook_bytes([
            {"小班号": "xb-01", "县(区)": "aa", "乡(镇、街道)": "bb", "村委会、社区": "cc",
             "村民小组": "dd", "现状地类": "乔木林地", "起源": "天然", "平均树高(m)": "99"},
            {"小班号": "xb-02", "县(区)": "aa", "乡(镇、街道)": "bb", "村委会、社区": "cc",
             "村民小组": "dd", "现状地类": "灌木林地"},
        ], params=params, header=header)
        preview = self.client.post(
            f"/admin/api/projects/{self.project_id}/update?dry=1",
            data={"file": (io.BytesIO(blob), "工作簿1.xlsx")},
            content_type="multipart/form-data")
        self.assertEqual(preview.status_code, 200, preview.get_data(as_text=True))
        pv = preview.get_json()["preview"]
        self.assertEqual(pv["matched"], 1)
        self.assertEqual(pv["added"], 1)
        self.assertEqual(pv["kept_old"], 0)
        self.assertEqual(pv["match_by"], "小班号")

        wrong = self.client.post(
            f"/admin/api/projects/{self.project_id}/update",
            data={"file": (io.BytesIO(blob), "工作簿1.xlsx"), "confirm": "错误文件名"},
            content_type="multipart/form-data")
        self.assertEqual(wrong.status_code, 400)

        done = self.client.post(
            f"/admin/api/projects/{self.project_id}/update",
            data={"file": (io.BytesIO(blob), "工作簿1.xlsx"), "confirm": "工作簿1.xlsx"},
            content_type="multipart/form-data")
        self.assertEqual(done.status_code, 200, done.get_data(as_text=True))
        result = done.get_json()
        self.assertTrue(result["backup"])
        self.assertTrue((self.tmp / "backups" / result["backup"]).is_file())

        project2 = self.project()
        rows = project2["subcompartments"]
        self.assertEqual(len(rows), 2)
        old = next(r for r in rows if r["natural_key"] == "xb-01")
        new = next(r for r in rows if r["natural_key"] == "xb-02")
        self.assertEqual(old["id"], sub_id)             # 原记录复用：照片/轨迹外键不丢
        self.assertEqual(old["uid"], "1")               # FID 保留
        self.assertEqual(new["uid"], "2")               # 新行分配新 FID
        # 录入值保留且优先于新底表
        self.assertEqual(old["fields"]["起源"], "人工")
        self.assertEqual(old["fields"]["平均树高(m)"], 11.5)
        # 未录入字段采用新底表
        self.assertEqual(old["fields"]["现状地类"], "乔木林地")
        self.assertEqual(old["track_points"], 1)
        self.assertEqual(old["photo_count"], 1)
        detail = self.detail(old["id"])
        self.assertEqual(detail["photos"][0]["id"], photo_id)
        self.assertEqual(detail["fields"]["县(区)"], "aa")
        self.assertEqual(self.detail(new["id"])["fields"]["现状地类"], "灌木林地")
        # 空值清除录入后能看到新底表
        res = self.client.put(f"/api/subcompartments/{sub_id}/survey",
                              json={"fields": {"平均树高(m)": ""}})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["fields"]["平均树高(m)"], 99)

    def test_archive_restore_soft_delete(self):
        data = DATA_XLSX.read_bytes()
        res = self.client.post("/admin/api/projects", data={
            "file": (io.BytesIO(data), "临时项目.xlsx")}, content_type="multipart/form-data")
        pid = res.get_json()["project"]["id"]
        wrong = self.client.post(f"/admin/api/projects/{pid}/archive",
                                 data={"confirm": "不对"})
        self.assertEqual(wrong.status_code, 400)
        ok = self.client.post(f"/admin/api/projects/{pid}/archive",
                              data={"confirm": "临时项目.xlsx"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get(f"/api/projects/{pid}").status_code, 400)
        self.assertEqual(self.client.get(f"/api/projects/{pid}/export.xlsx").status_code, 400)
        restore = self.client.post(f"/admin/api/projects/{pid}/restore")
        self.assertEqual(restore.status_code, 200)
        self.assertEqual(self.client.get(f"/api/projects/{pid}").status_code, 200)


class AuthAndSeedTests(unittest.TestCase):
    def test_requires_login_when_no_local_user(self):
        tmp = Path(tempfile.mkdtemp(prefix="outsurvey_auth_"))
        try:
            app2 = app_module.create_app("", {
                "TESTING": True, "DATABASE": str(tmp / "t.sqlite3"),
                "UPLOAD_DIR": str(tmp / "u"), "PHOTO_DIR": str(tmp / "p"),
                "BACKUP_DIR": str(tmp / "b"), "SEED_XLSX": "",
                "LOCAL_DEV_USER": "", "SECRET_KEY": "unit-test-secret",
                "FOREST_DB": "",
            })
            client = app2.test_client()
            res = client.get("/api/projects")
            self.assertEqual(res.status_code, 401)
            self.assertTrue(res.get_json()["login_url"].startswith("/forest/login"))
            res = client.get("/admin/api/projects")
            self.assertEqual(res.status_code, 401)
            res = client.get("/admin/")
            self.assertEqual(res.status_code, 302)
            self.assertIn("/forest/login", res.headers["Location"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_concurrent_seed_creates_single_project(self):
        """2 个 worker 并发启动只导入 1 个种子项目（BEGIN IMMEDIATE 抢锁复核）。

        回归：线上首次部署时 gunicorn 2 worker 同时 seed，建出了 2 个同名「工作簿1.xlsx」项目。
        用慢解析把竞态窗口拉长；未加锁时两个线程都会通过 COUNT 检查并各插一份。
        """
        tmp = Path(tempfile.mkdtemp(prefix="outsurvey_seed_race_"))
        config = {
            "TESTING": True, "DATABASE": str(tmp / "t.sqlite3"),
            "UPLOAD_DIR": str(tmp / "u"), "PHOTO_DIR": str(tmp / "p"),
            "BACKUP_DIR": str(tmp / "b"), "SEED_XLSX": str(DATA_XLSX),
            "LOCAL_DEV_USER": "管理员", "SECRET_KEY": "unit-test-secret",
        }
        original_parse = app_module.parse_blob
        barrier = threading.Barrier(2)
        errors = []

        def slow_parse(*args, **kwargs):
            time.sleep(0.15)
            return original_parse(*args, **kwargs)

        def boot():
            try:
                barrier.wait(timeout=5)
                app_module.create_app("", dict(config))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        try:
            with mock.patch.object(app_module, "parse_blob", side_effect=slow_parse):
                threads = [threading.Thread(target=boot) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=20)
            self.assertEqual(errors, [])
            app2 = app_module.create_app("", dict(config))
            projects = app2.test_client().get("/api/projects").get_json()["projects"]
            self.assertEqual(len(projects), 1)
            self.assertEqual(projects[0]["filename"], "工作簿1.xlsx")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_seed_imports_provided_workbook(self):
        tmp = Path(tempfile.mkdtemp(prefix="outsurvey_seed_"))
        try:
            app2 = app_module.create_app("", {
                "TESTING": True, "DATABASE": str(tmp / "t.sqlite3"),
                "UPLOAD_DIR": str(tmp / "u"), "PHOTO_DIR": str(tmp / "p"),
                "BACKUP_DIR": str(tmp / "b"), "SEED_XLSX": str(DATA_XLSX),
                "LOCAL_DEV_USER": "管理员", "SECRET_KEY": "unit-test-secret",
            })
            client = app2.test_client()
            projects = client.get("/api/projects").get_json()["projects"]
            self.assertEqual(len(projects), 1)
            self.assertEqual(projects[0]["subcompartment_count"], 1)
            self.assertEqual(projects[0]["params"]["项目名称"], "2026年度威信县中幼林抚育")
            detail = client.get(f"/api/subcompartments/{projects[0]['subcompartments'][0]['id']}").get_json() \
                if False else None
            project = client.get(f"/api/projects/{projects[0]['id']}").get_json()
            self.assertEqual(project["subcompartments"][0]["natural_key"], "xb-01")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
