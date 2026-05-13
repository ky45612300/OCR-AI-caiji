import os
import time

from umi_log import logger
from .page import Page
from ..image_controller.image_provider import PixmapProvider
from ..mission.mission_ocr import MissionOCR
from ..utils.llm_field_collector import (
    collect_fields,
    collect_fields_by_rules,
    list_models,
    parse_fields_text,
    prepare_output_dir,
    resolve_output_dir,
    save_detail_record,
    save_error_record,
    save_record,
    save_sample_record,
    test_connection,
    write_last_run,
)
from ..utils.ocr_text_cache import get_latest_ocr_text
from ..utils.thread_pool import threadRun
from ..ocr.output.tools import getDataText


class FieldCollector(Page):
    def fetchModels(self, configDict):
        try:
            llm_info = self._get_llm_info(configDict)
        except Exception as exc:
            return f"[Error] {exc}"
        threadRun(self._fetch_models_task, llm_info)
        return "[Success]"

    def testConnection(self, configDict):
        try:
            llm_info = self._get_llm_info(configDict)
        except Exception as exc:
            return f"[Error] {exc}"
        threadRun(self._test_connection_task, llm_info)
        return "[Success]"

    def collectImgID(self, imgID, configDict):
        if not imgID:
            return "[Error] 未获取到截图。"
        if imgID.startswith("["):
            return imgID
        pixmap = PixmapProvider.getPixmap(imgID)
        if not pixmap:
            return f'[Error] 找不到图片缓存：{imgID}'
        bytes_data = PixmapProvider.toBytes(pixmap)
        source_items = [
            {
                "source_type": "imgID",
                "imgID": imgID,
                "bytes": bytes_data,
                "source_label": "screenshot",
            }
        ]
        return self._start_collect(source_items, configDict)

    def collectPaths(self, paths, configDict):
        valid_paths = [path for path in (paths or []) if os.path.isfile(path)]
        if not valid_paths:
            return "[Error] 没有可用图片路径。"
        source_items = [
            {
                "source_type": "path",
                "imgPath": path,
                "path": path,
                "source_label": path,
            }
            for path in valid_paths
        ]
        return self._start_collect(source_items, configDict)

    def collectText(self, text, configDict):
        text = (text or "").strip()
        if not text:
            return "[Error] 剪贴板文本为空。"
        source_items = [
            {
                "source_type": "text",
                "text": text,
                "source_label": "clipboard-text",
            }
        ]
        return self._start_collect(source_items, configDict)

    def collectLatestScreenshotOcr(self, configDict):
        latest = get_latest_ocr_text()
        text = (latest.get("text") or "").strip()
        if not text:
            return "[Error] 暂无可读取的截图OCR文本。请先在“截图OCR”页完成一次识别。"
        source_items = [
            {
                "source_type": "text",
                "text": text,
                "source_label": latest.get("source_label", "screenshot-ocr"),
                "source_info": latest,
            }
        ]
        return self._start_collect(source_items, configDict)

    def saveSample(self, configDict):
        threadRun(self._save_sample_task, dict(configDict))
        return "[Success]"

    def resolveOutputDir(self, configDict):
        info = prepare_output_dir(
            configDict.get("collect.outputDir", ""),
            configDict.get("collect.fields", ""),
            configDict.get("collect.saveMode", "both"),
            bool(configDict.get("collect.includeOcrText", True)),
        )
        return info["dir"]

    def _start_collect(self, source_items, configDict):
        try:
            self._validate_collect_config(configDict)
        except Exception as exc:
            return f"[Error] {exc}"
        threadRun(self._collect_task, source_items, dict(configDict))
        return "[Success]"

    def _get_llm_info(self, configDict):
        base_url = (configDict.get("llm.baseUrl") or "").strip()
        timeout_sec = float(configDict.get("llm.timeoutSec", 30))
        api_key = (configDict.get("llm.apiKey") or "").strip()
        model = (configDict.get("llm.model") or "").strip()
        temperature = float(configDict.get("llm.temperature", 0))
        system_prompt = configDict.get("llm.systemPrompt", "") or ""
        return {
            "base_url": base_url,
            "api_key": api_key,
            "model": model,
            "timeout_sec": timeout_sec,
            "temperature": temperature,
            "system_prompt": system_prompt,
        }

    def _validate_collect_config(self, configDict):
        llm_info = self._get_llm_info(configDict)
        extract_mode = configDict.get("collect.extractMode", "rules_first")
        if extract_mode == "llm_only" and not llm_info["base_url"]:
            raise ValueError("请先填写大模型接口地址。")
        if extract_mode == "llm_only" and not llm_info["model"]:
            raise ValueError("请先填写模型名。")
        fields_text = (configDict.get("collect.fields") or "").strip()
        if not fields_text:
            raise ValueError("请先填写采集字段。")
        prepare_output_dir(
            configDict.get("collect.outputDir", ""),
            fields_text,
            configDict.get("collect.saveMode", "both"),
            bool(configDict.get("collect.includeOcrText", True)),
        )

    def _fetch_models_task(self, llm_info):
        try:
            result = list_models(
                llm_info["base_url"],
                llm_info["api_key"],
                llm_info["timeout_sec"],
            )
            payload = {
                "ok": True,
                "models": result["models"],
                "message": f"已整理出 {len(result['models'])} 个可用文本模型。",
            }
        except Exception as exc:
            payload = {"ok": False, "models": [], "message": str(exc)}
        self.callQmlInMain("onModelsFetched", payload)

    def _test_connection_task(self, llm_info):
        try:
            result = test_connection(
                llm_info["base_url"],
                llm_info["api_key"],
                llm_info["timeout_sec"],
                llm_info["model"],
            )
            payload = {
                "ok": True,
                "models": result["models"],
                "model": result["model"],
                "message": result["message"],
            }
        except Exception as exc:
            payload = {"ok": False, "models": [], "model": "", "message": str(exc)}
        self.callQmlInMain("onConnectionTested", payload)

    def _collect_task(self, source_items, configDict):
        total = len(source_items)
        success_count = 0
        last_message = ""
        self.callQmlInMain("onCollectBatchStart", total)
        llm_info = self._get_llm_info(configDict)
        save_mode = configDict.get("collect.saveMode", "both")
        output_dir = configDict.get("collect.outputDir", "")
        file_prefix = configDict.get("collect.filePrefix", "")
        include_ocr_text = bool(configDict.get("collect.includeOcrText", True))
        fields_text = configDict.get("collect.fields", "")
        extract_mode = configDict.get("collect.extractMode", "rules_first")
        output_info = prepare_output_dir(
            output_dir,
            fields_text,
            save_mode,
            include_ocr_text,
        )
        resolved_output_dir = output_info["dir"]
        write_last_run(
            resolved_output_dir,
            {
                "status": "running",
                "message": f"开始采集，共 {total} 项。",
                "total": total,
                "success_count": 0,
                "paths": output_info,
            },
        )

        for index, source in enumerate(source_items, start=1):
            payload = {
                "ok": False,
                "index": index,
                "total": total,
                "outputDir": resolved_output_dir,
            }
            try:
                text_info = self._read_source_text(source, configDict)
                payload["ocr"] = text_info["ocr"]
                payload["source"] = {
                    "imgID": source.get("imgID", ""),
                    "imgPath": source.get("imgPath", ""),
                    "type": source.get("source_type", ""),
                    "label": source.get("source_label", ""),
                }
                payload["sourceLabel"] = source.get("source_label", "")

                ocr_text = payload["ocr"]["text"]
                collect_res = self._extract_fields(
                    llm_info,
                    fields_text,
                    ocr_text,
                    extract_mode,
                )
                timestamp = text_info["timestamp"]
                saved_paths = save_record(
                    resolved_output_dir,
                    file_prefix,
                    save_mode,
                    timestamp,
                    collect_res["model"],
                    payload["sourceLabel"],
                    ocr_text,
                    collect_res["fields"],
                    include_ocr_text,
                    collect_res.get("channel", ""),
                )
                saved_paths["details"] = save_detail_record(
                    resolved_output_dir,
                    {
                        "channel": collect_res.get("channel", ""),
                        "model": collect_res["model"],
                        "source": payload["source"],
                        "ocr_text": ocr_text,
                        "fields": collect_res["fields"],
                        "row": collect_res["row"],
                        "raw_content": collect_res["raw_content"],
                        "raw_response": collect_res.get("raw_response", {}),
                        "match_count": collect_res.get("match_count", None),
                    },
                )
                saved_paths["last_run"] = write_last_run(
                    resolved_output_dir,
                    {
                        "status": "success",
                        "message": f"{collect_res['model']}完成，结果已追加到 records.csv。",
                        "index": index,
                        "total": total,
                        "success_count": success_count + 1,
                        "channel": collect_res.get("channel", ""),
                        "model": collect_res["model"],
                        "source": payload["source"],
                        "fields": collect_res["fields"],
                        "paths": saved_paths,
                    },
                )
                payload["ok"] = True
                payload["timestamp"] = timestamp
                payload["channel"] = collect_res.get("channel", "")
                payload["model"] = collect_res["model"]
                payload["fields"] = collect_res["fields"]
                payload["row"] = collect_res["row"]
                payload["rawContent"] = collect_res["raw_content"]
                payload["savedPaths"] = saved_paths
                payload["message"] = f"{collect_res['model']}完成，已写入 records.csv。"
                success_count += 1
                last_message = payload["message"]
            except Exception as exc:
                logger.error("FieldCollector collect task failed.", exc_info=True, stack_info=True)
                payload.setdefault("fields", [])
                payload.setdefault("row", {})
                payload.setdefault("rawContent", "")
                payload["message"] = str(exc)
                try:
                    error_path = save_error_record(
                        resolved_output_dir,
                        file_prefix,
                        time.time(),
                        payload.get("sourceLabel", source.get("source_label", "")),
                        payload["message"],
                        payload.get("ocr", {}).get("text", ""),
                    )
                    saved_paths = {"error": error_path}
                    saved_paths["last_run"] = write_last_run(
                        resolved_output_dir,
                        {
                            "status": "error",
                            "message": payload["message"],
                            "index": index,
                            "total": total,
                            "success_count": success_count,
                            "source": payload.get("source", {}),
                            "paths": saved_paths,
                        },
                    )
                    payload["savedPaths"] = saved_paths
                except Exception as save_exc:
                    payload["savedPaths"] = {}
                    payload["message"] = f"{payload['message']}；同时写入错误记录失败：{save_exc}"
                last_message = payload["message"]
            self.callQmlInMain("onCollectResult", payload)

        self.callQmlInMain(
            "onCollectBatchEnd",
            {
                "ok": success_count == total and total > 0,
                "successCount": success_count,
                "total": total,
                "message": last_message,
            },
        )

    def _save_sample_task(self, configDict):
        self.callQmlInMain("onCollectBatchStart", 1)
        output_dir = configDict.get("collect.outputDir", "")
        save_mode = configDict.get("collect.saveMode", "both")
        file_prefix = configDict.get("collect.filePrefix", "")
        include_ocr_text = bool(configDict.get("collect.includeOcrText", True))
        fields_text = configDict.get("collect.fields", "")
        resolved_output_dir = resolve_output_dir(output_dir)
        payload = {
            "ok": False,
            "index": 1,
            "total": 1,
            "outputDir": resolved_output_dir,
            "sourceLabel": "sample",
            "source": {"type": "sample", "label": "sample", "imgID": "", "imgPath": ""},
            "ocr": {"code": 0, "text": "", "raw": {"code": 0, "data": []}},
        }
        try:
            field_defs = parse_fields_text(fields_text)
            paths = save_sample_record(
                resolved_output_dir,
                file_prefix,
                save_mode,
                fields_text,
                include_ocr_text,
            )
            payload["ok"] = True
            payload["channel"] = "测试"
            payload["model"] = "测试写入"
            sample_values = {
                "公司名称": "示例科技有限公司",
                "姓名/法人": "张三",
                "电话": "13800138000",
                "邮箱": "demo@example.com",
                "地址": "上海市徐汇区示例路 100 号",
            }
            payload["fields"] = [
                {
                    "name": item["name"],
                    "description": item["description"],
                    "value": sample_values.get(item["name"], f"测试{item['name']}"),
                }
                for item in field_defs
            ]
            payload["row"] = {item["name"]: item["value"] for item in payload["fields"]}
            payload["ocr"]["text"] = "\n".join(
                [f"{item['name']}：{item['value']}" for item in payload["fields"]]
            )
            payload["rawContent"] = "测试样例，无需调用模型。"
            payload["savedPaths"] = paths
            payload["message"] = "测试样例已写入 records.csv。"
            summary = {"ok": True, "successCount": 1, "total": 1, "message": payload["message"]}
        except Exception as exc:
            logger.error("FieldCollector save sample failed.", exc_info=True, stack_info=True)
            payload["fields"] = []
            payload["row"] = {}
            payload["rawContent"] = ""
            payload["message"] = str(exc)
            try:
                error_path = save_error_record(
                    resolved_output_dir,
                    file_prefix,
                    time.time(),
                    "sample",
                    payload["message"],
                    "",
                )
                payload["savedPaths"] = {"error": error_path}
            except Exception:
                payload["savedPaths"] = {}
            summary = {"ok": False, "successCount": 0, "total": 1, "message": payload["message"]}
        self.callQmlInMain("onCollectResult", payload)
        self.callQmlInMain("onCollectBatchEnd", summary)

    def _extract_fields(self, llm_info, fields_text, ocr_text, extract_mode):
        extract_mode = extract_mode or "rules_first"
        if extract_mode in ("rules_first", "rules_only"):
            rule_res = collect_fields_by_rules(fields_text, ocr_text)
            if (
                extract_mode == "rules_only"
                or rule_res.get("match_count", 0) > 0
                or not (llm_info["base_url"] and llm_info["model"])
            ):
                return rule_res

        if not llm_info["base_url"]:
            raise ValueError("规则未提取到字段，请填写大模型接口地址后重试。")
        if not llm_info["model"]:
            raise ValueError("规则未提取到字段，请填写模型名后重试。")
        return collect_fields(
            llm_info["base_url"],
            llm_info["api_key"],
            llm_info["model"],
            fields_text,
            ocr_text,
            llm_info["timeout_sec"],
            llm_info["temperature"],
            llm_info["system_prompt"],
        )

    def _read_source_text(self, source, configDict):
        if source.get("source_type") == "text":
            text = (source.get("text") or "").strip()
            if not text:
                raise RuntimeError("剪贴板文本为空。")
            return {
                "timestamp": time.time(),
                "ocr": {
                    "code": 100,
                    "text": text,
                    "raw": {
                        "code": 0,
                        "data": [],
                        "message": "剪贴板文本直接采集，无需 OCR。",
                    },
                },
            }

        ocr_res = self._run_ocr(source, configDict)
        ocr_text = getDataText(ocr_res["data"]) if ocr_res.get("code") == 100 else ""
        if ocr_res.get("code") != 100:
            raise RuntimeError(
                ocr_res.get("data")
                or f"OCR 识别失败，状态码：{ocr_res.get('code', 0)}"
            )
        if not (ocr_text or "").strip():
            raise RuntimeError("OCR 没有识别到可采集文本。")
        return {
            "timestamp": ocr_res.get("timestamp", time.time()),
            "ocr": {
                "code": ocr_res.get("code", 0),
                "text": ocr_text,
                "raw": ocr_res,
            },
        }

    def _run_ocr(self, source, configDict):
        if "bytes" in source:
            res_list = MissionOCR.addMissionWait(configDict, {"bytes": source["bytes"]})
        elif "path" in source:
            res_list = MissionOCR.addMissionWait(configDict, {"path": source["path"]})
        else:
            raise RuntimeError("不支持的图片来源。")
        if not res_list or "result" not in res_list[0]:
            raise RuntimeError("OCR 没有返回结果。")
        return res_list[0]["result"]
