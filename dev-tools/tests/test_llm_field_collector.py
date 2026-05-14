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
    AI_CHANNEL,
    RULE_CHANNEL,
    collect_fields,
    collect_fields_by_rules,
    get_channel_output_dir,
    get_enabled_collect_channels,
    list_models,
    migrate_legacy_output_into_rule_dir,
    parse_fields_text,
    parse_rule_prompt,
    prepare_output_dir,
    refine_rule_prompt,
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

    def test_collect_fields_by_rules_applies_rule_prompt(self):
        text = "\n".join(
            [
                "深圳市乐派商显科技有限公司江分公司经营异常",
                "负责人：蒋生辉",
                "电话：18807373359",
                "地址：湖南省益阳市沅江市琼湖办事处金橙家园4-5号风险扫描|1条自身风险",
            ]
        )
        rule_prompt = "\n".join(
            [
                "字段别名:",
                "- 姓名/法人: 负责人",
                "截断关键词:",
                "- 地址: 风险扫描",
                "字段清洗:",
                "- 公司名称: 经营异常",
            ]
        )
        parsed = parse_rule_prompt(rule_prompt)
        self.assertEqual(parsed["aliases"]["contact"], ["负责人"])
        res = collect_fields_by_rules(
            "公司名称\n姓名/法人\n电话\n邮箱\n地址",
            text,
            rule_prompt,
        )
        self.assertEqual(res["row"]["公司名称"], "深圳市乐派商显科技有限公司江分公司")
        self.assertEqual(res["row"]["姓名/法人"], "蒋生辉")
        self.assertEqual(res["row"]["地址"], "湖南省益阳市沅江市琼湖办事处金橙家园4-5号")

    def test_refine_rule_prompt(self):
        res = refine_rule_prompt(
            self.base_url,
            "",
            "model-a",
            "姓名\n电话\n地址",
            "负责人当姓名，地址去掉风险扫描",
            5,
            0,
        )
        self.assertTrue(res["rules"])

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
            self.assertIn("姓名", csv_text)
            self.assertNotIn("采集方式", csv_text)
            self.assertNotIn("模型", csv_text)
            self.assertNotIn("来源", csv_text)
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
            self.assertIn("公司名称", csv_text)
            self.assertNotIn("采集方式", csv_text)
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
            self.assertNotIn("测试", csv_text)
            rows = list(csv.DictReader(csv_text.splitlines()))
            self.assertEqual(rows[0]["电话"], '="13800138000"')

    def test_channel_switches_and_output_dirs(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            config = {
                "collect.enableRules": True,
                "collect.enableAI": True,
                "collect.outputDir": temp_dir,
                "collect.rulesOutputDir": "./field_collector_output/规则采集",
                "collect.aiOutputDir": "./field_collector_output/AI采集",
            }
            self.assertEqual(get_enabled_collect_channels(config), [RULE_CHANNEL, AI_CHANNEL])
            self.assertEqual(
                get_channel_output_dir(config, RULE_CHANNEL),
                str(Path(temp_dir) / "规则采集"),
            )
            self.assertEqual(
                get_channel_output_dir(config, AI_CHANNEL),
                str(Path(temp_dir) / "AI采集"),
            )

            config["collect.enableRules"] = False
            self.assertEqual(get_enabled_collect_channels(config), [AI_CHANNEL])

    def test_same_channel_dirs_are_split_into_subdirs(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            same_dir = str(Path(temp_dir) / "测试采集")
            config = {
                "collect.enableRules": True,
                "collect.enableAI": True,
                "collect.rulesOutputDir": same_dir,
                "collect.aiOutputDir": same_dir,
            }
            self.assertEqual(
                get_channel_output_dir(config, RULE_CHANNEL),
                str(Path(same_dir) / "规则采集"),
            )
            self.assertEqual(
                get_channel_output_dir(config, AI_CHANNEL),
                str(Path(same_dir) / "AI采集"),
            )

    def test_parent_and_ai_subdir_are_split_into_rule_and_ai_subdirs(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            base_dir = Path(temp_dir) / "测试采集"
            config = {
                "collect.enableRules": True,
                "collect.enableAI": True,
                "collect.rulesOutputDir": str(base_dir),
                "collect.aiOutputDir": str(base_dir / "AI采集"),
            }
            self.assertEqual(
                get_channel_output_dir(config, RULE_CHANNEL),
                str(base_dir / "规则采集"),
            )
            self.assertEqual(
                get_channel_output_dir(config, AI_CHANNEL),
                str(base_dir / "AI采集"),
            )

    def test_hidden_output_dir_channel_subdir_uses_parent_root(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            base_dir = Path(temp_dir) / "测试采集"
            config = {
                "collect.enableRules": True,
                "collect.enableAI": True,
                "collect.outputDir": str(base_dir / "AI采集"),
                "collect.rulesOutputDir": "./field_collector_output/规则采集",
                "collect.aiOutputDir": "./field_collector_output/AI采集",
            }
            self.assertEqual(
                get_channel_output_dir(config, RULE_CHANNEL),
                str(base_dir / "规则采集"),
            )
            self.assertEqual(
                get_channel_output_dir(config, AI_CHANNEL),
                str(base_dir / "AI采集"),
            )

    def test_migrate_legacy_output_into_rule_dir(self):
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            base_dir = Path(temp_dir) / "测试采集"
            base_dir.mkdir()
            (base_dir / "records.csv").write_text(
                "公司名称,姓名/法人,电话,邮箱,地址\n旧公司,旧法人,=\"13800138000\",old@example.com,旧地址\n",
                encoding="utf-8-sig",
            )
            (base_dir / "records.txt").write_text("旧规则文本\n", encoding="utf-8")
            (base_dir / "details.jsonl").write_text('{"channel":"规则"}\n', encoding="utf-8")
            (base_dir / "errors.txt").write_text("旧错误\n", encoding="utf-8")
            (base_dir / "last_run.json").write_text('{"status":"legacy"}', encoding="utf-8")
            config = {
                "collect.enableRules": True,
                "collect.enableAI": True,
                "collect.outputDir": str(base_dir),
                "collect.rulesOutputDir": "./field_collector_output/规则采集",
                "collect.aiOutputDir": "./field_collector_output/AI采集",
            }

            migrated = migrate_legacy_output_into_rule_dir(config)
            rule_dir = base_dir / "规则采集"
            self.assertTrue(migrated)
            self.assertFalse((base_dir / "records.csv").exists())
            self.assertTrue((rule_dir / "records.csv").exists())
            self.assertTrue((rule_dir / "records.txt").exists())
            self.assertTrue((rule_dir / "details.jsonl").exists())
            self.assertTrue((rule_dir / "errors.txt").exists())
            self.assertTrue(list(rule_dir.glob("last_run_legacy_*.json")))
            rows = list(csv.DictReader((rule_dir / "records.csv").read_text(encoding="utf-8-sig").splitlines()))
            self.assertEqual(rows[0]["公司名称"], "旧公司")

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
                        "collect.enableRules=true",
                        "collect.enableAI=false",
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
            csv_path = output_dir / "规则采集" / "records.csv"
            self.assertTrue(csv_path.exists())
            rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8-sig").splitlines()))
            self.assertEqual(rows[0]["公司名称"], "湖南今龙信息技术有限公司")
            self.assertEqual(rows[0]["姓名/法人"], "胡雄伟")
            self.assertEqual(rows[0]["电话"], '="15773226622"')
            self.assertNotIn("采集方式", rows[0])
            self.assertTrue((output_dir / "规则采集" / "details.jsonl").exists())

    def test_auto_collect_ocr_text_writes_rule_and_ai_dirs(self):
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory(dir="F:\\CodexTemp") as temp_dir:
            output_dir = Path(temp_dir) / "out"
            settings = Path(temp_dir) / ".settings"
            settings.write_text(
                "\n".join(
                    [
                        "[FieldCollector]",
                        "collect.fields=姓名\\n电话\\n地址",
                        f"collect.outputDir={output_dir.as_posix()}",
                        "collect.enableRules=true",
                        "collect.enableAI=true",
                        f"collect.rulesOutputDir={(output_dir / 'mix').as_posix()}",
                        f"collect.aiOutputDir={(output_dir / 'mix').as_posix()}",
                        "collect.saveMode=csv",
                        f"llm.baseUrl={self.base_url}",
                        "llm.model=model-a",
                    ]
                ),
                encoding="utf-8",
            )
            os.chdir(temp_dir)
            try:
                result = auto_collect_ocr_text(
                    "姓名：李四\n电话：13900000000\n地址：北京市海淀区",
                    "screenshot-ocr",
                )
            finally:
                os.chdir(old_cwd)

            self.assertTrue(result["ok"])
            rule_csv = output_dir / "mix" / "规则采集" / "records.csv"
            ai_csv = output_dir / "mix" / "AI采集" / "records.csv"
            self.assertTrue(rule_csv.exists())
            self.assertTrue(ai_csv.exists())
            rule_rows = list(csv.DictReader(rule_csv.read_text(encoding="utf-8-sig").splitlines()))
            ai_rows = list(csv.DictReader(ai_csv.read_text(encoding="utf-8-sig").splitlines()))
            self.assertEqual(rule_rows[0]["姓名"], "李四")
            self.assertEqual(ai_rows[0]["姓名"], "张三")
            self.assertNotIn("采集方式", rule_rows[0])
            self.assertNotIn("采集方式", ai_rows[0])


if __name__ == "__main__":
    unittest.main()
