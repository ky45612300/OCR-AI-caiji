import json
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
    list_models,
    parse_fields_text,
    resolve_output_dir,
    save_error_record,
    save_record,
    test_connection,
)


class _FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/v1/models":
            self._write_json({"data": [{"id": "model-a"}, {"id": "model-b"}]})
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
        self.assertEqual(info["models"], ["model-a", "model-b"])

    def test_test_connection(self):
        info = test_connection(self.base_url, "", 5, "")
        self.assertTrue(info["ok"])
        self.assertEqual(info["model"], "model-a")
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
            self.assertTrue(txt_path.exists())
            self.assertTrue(csv_path.exists())
            self.assertIn("姓名: 张三", txt_path.read_text(encoding="utf-8"))
            self.assertIn("姓名", csv_path.read_text(encoding="utf-8-sig"))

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
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn("error: 模型返回不是 JSON", text)
            self.assertIn("ocr_text:", text)


if __name__ == "__main__":
    unittest.main()
