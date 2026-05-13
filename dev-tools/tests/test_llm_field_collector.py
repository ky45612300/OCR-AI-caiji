import csv
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PY_SRC = PROJECT_ROOT / "UmiOCR-data" / "py_src"
if str(PY_SRC) not in sys.path:
    sys.path.insert(0, str(PY_SRC))

from utils.llm_field_collector import (  # noqa: E402
    collect_fields,
    collect_fields_by_rules,
    list_models,
    parse_fields_text,
    prepare_output_dir,
    resolve_output_dir,
    save_error_record,
    save_record,
    save_sample_record,
    test_connection,
    write_last_run,
)
from utils.field_collector_auto import auto_collect_ocr_text  # noqa: E402
from utils.ocr_text_cache import get_latest_ocr_text, set_latest_ocr_text  # noqa: E402


class _FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/v1/models":
            self._write_json(
                {
                    "data": [
                        {"id": "text-embedding-3-large"},
                        {"id": "model-a"},
                        {"id": "tts-1"},
                        {"id": "gpt-4o-mini"},
                        {"id": "model-b"},
                    ]
                }
            )
            return
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        content_length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        messages = payload.get("messages", [])
        prompt = messages[-1]["content"] if messages else ""
        if "Reply with OK." in prompt:
            content = "OK"
        else:
            content = (
                "```json\n"
                '{"姓名":"张三","电话":"13800138000","地址":"上海市徐汇区"}'
                "\n```"
            )
        self._write_json({"choices": [{"message": {"content": content}}]})

    def _write_json(self, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LlmFieldCollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_parse_fields_text(self):
        fields = parse_fields_text("姓名\n电话|手机号码\n地址：收件地址\n姓名")
        self.assertEqual(
            fields,
            [
                {"name": "姓名", "description": ""},
                {"name": "电话", "description": "手机号码"},
                {"name": "地址", "description": "收件地址"},
            ],
        )

    def test_list_models(self):
        info = list_models(self.base_url, "", 5)
        self.assertEqual(info["models"], ["gpt-4o-mini", "model-a", "model-b"])
        self.assertIn("text-embedding-3-large", info["all_models"])

    def test_test_connection(self):
        info = test_connection(self.base_url, "", 5, "")
        self.assertTrue(info["ok"])
        self.assertEqual(info["model"], "gpt-4o-mini")
        self.assertEqual(info["message"], "OK")

    def test_collect_fields(self):
        res = collect_fields(
            self.base_url,
            "",
            "model-a",
            "姓名\n电话\n地址",
            "姓名 张三 电话 13800138000 地址 上海市徐汇区",
            5,
            0,
            "",
        )
        self.assertEqual(
            [item["value"] for item in res["fields"]],
            ["张三", "13800138000", "上海市徐汇区"],
        )

    def test_collect_fields_by_rules(self):
        text = "\n".join(
            [
                "湖南今龙信息技术有限公司小微企业",
                "法定代表人：胡雄伟",
                "存续",
                "注册资本：500万元",
                "电话：15773226622 更多1",
                "邮箱：hello@example.com",
                "地址：湖南市岳塘区荷塘乡滴水埠村高家组",
                "成立日期：2016-09-21",
            ]
        )
        res = collect_fields_by_rules(
            "公司名称\n姓名/法人|联系人姓名或法定代表人\n电话\n邮箱\n地址",
            text,
        )
        self.assertEqual(res["row"]["公司名称"], "湖南今龙信息技术有限公司")
        self.assertEqual(res["row"]["姓名/法人"], "胡雄伟")
        self.assertEqual(res["row"]["电话"], "15773226622")
        self.assertEqual(res["row"]["邮箱"], "hello@example.com")
        self.assertEqual(res["row"]["地址"], "湖南市岳塘区荷塘乡滴水埠村高家组")
        self.assertEqual(res["match_count"], 5)

    def test_save_record(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            paths = save_record(
                temp_dir,
                "collect",
                "both",
                1710000000,
                "model-a",
                "screenshot",
                "姓名 张三",
                [{"name": "姓名", "description": "", "value": "张三"}],
                True,
            )
            txt_path = Path(paths["txt"])
            csv_path = Path(paths["csv"])
            self.assertEqual(txt_path.name, "records.txt")
            self.assertEqual(csv_path.name, "records.csv")
            self.assertTrue(txt_path.exists())
            self.assertTrue(csv_path.exists())
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("姓名: 张三", txt_path.read_text(encoding="utf-8"))
            self.assertIn("采集方式", csv_text)
            self.assertIn("AI", csv_text)
            self.assertIn("姓名", csv_text)
            self.assertNotIn("ocr_text", csv_text)

    def test_resolve_output_dir_accepts_file_url(self):
        path = resolve_output_dir("file:///F:/CodexTemp/field-output")
        self.assertEqual(path, r"F:\CodexTemp\field-output")

    def test_save_error_record(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            path = save_error_record(
                temp_dir,
                "collect",
                1710000000,
                "screenshot",
                "模型返回不是 JSON",
                "姓名 张三",
            )
            self.assertEqual(Path(path).name, "errors.txt")
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn("error: 模型返回不是 JSON", text)
            self.assertIn("ocr_text:", text)

    def test_prepare_output_dir_creates_visible_files(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            paths = prepare_output_dir(
                temp_dir,
                "公司名称\n姓名/法人\n电话\n邮箱\n地址",
                "both",
                True,
            )
            self.assertTrue(Path(paths["csv"]).exists())
            self.assertTrue(Path(paths["txt"]).exists())
            self.assertTrue(Path(paths["last_run"]).exists())
            self.assertEqual(Path(paths["csv"]).name, "records.csv")
            csv_text = Path(paths["csv"]).read_text(encoding="utf-8-sig")
            self.assertIn("采集方式", csv_text)
            self.assertIn("公司名称", csv_text)
            self.assertNotIn("ocr_text", csv_text)

    def test_write_last_run(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            path = write_last_run(temp_dir, {"status": "success", "message": "ok"})
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "success")
            self.assertEqual(Path(path).name, "last_run.json")

    def test_save_sample_record(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            paths = save_sample_record(
                temp_dir,
                "collect",
                "both",
                "公司名称\n姓名/法人\n电话\n邮箱\n地址",
                True,
            )
            self.assertTrue(Path(paths["csv"]).exists())
            self.assertTrue(Path(paths["last_run"]).exists())
            self.assertTrue(Path(paths["details"]).exists())
            csv_text = Path(paths["csv"]).read_text(encoding="utf-8-sig")
            self.assertIn("示例科技有限公司", csv_text)
            self.assertIn("测试", csv_text)
            rows = list(csv.DictReader(csv_text.splitlines()))
            self.assertEqual(rows[0]["电话"], '="13800138000"')

    def test_ocr_text_cache(self):
        set_latest_ocr_text("公司名称：缓存测试有限公司", "screenshot-ocr", {"code": 100})
        latest = get_latest_ocr_text()
        self.assertEqual(latest["text"], "公司名称：缓存测试有限公司")
        self.assertEqual(latest["source_label"], "screenshot-ocr")

    def test_auto_collect_ocr_text_reads_settings_and_writes_row(self):
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            output_dir = Path(temp_dir) / "out"
            settings = Path(temp_dir) / ".settings"
            settings.write_text(
                "\n".join(
                    [
                        "[FieldCollector]",
                        "collect.fields=\\x516c\\x53f8\\x540d\\x79f0\\n\\x59d3\\x540d/\\x6cd5\\x4eba\\n\\x7535\\x8bdd\\n\\x90ae\\x7bb1\\n\\x5730\\x5740",
                        f"collect.outputDir={output_dir.as_posix()}",
                        "collect.saveMode=csv",
                        "collect.filePrefix=field_collect",
                        "collect.includeOcrText=true",
                    ]
                ),
                encoding="utf-8",
            )
            os.chdir(temp_dir)
            try:
                result = auto_collect_ocr_text(
                    "\n".join(
                        [
                            "湖南今龙信息技术有限公司存续小微企业",
                            "法定代表人：胡雄伟",
                            "电话：15773226622 更多1",
                            "地址：湘潭市岳塘区荷塘乡滴水埠村高家组",
                        ]
                    ),
                    "screenshot-ocr",
                )
            finally:
                os.chdir(old_cwd)
            self.assertTrue(result["ok"])
            csv_path = output_dir / "records.csv"
            self.assertTrue(csv_path.exists())
            rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8-sig").splitlines()))
            self.assertEqual(rows[0]["采集方式"], "规则")
            self.assertEqual(rows[0]["公司名称"], "湖南今龙信息技术有限公司")
            self.assertEqual(rows[0]["姓名/法人"], "胡雄伟")
            self.assertEqual(rows[0]["电话"], '="15773226622"')
            self.assertTrue((output_dir / "details.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
