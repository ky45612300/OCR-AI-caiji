import os
import time

from umi_log import logger
from .page import Page
from ..image_controller.image_provider import PixmapProvider
from ..mission.mission_ocr import MissionOCR
from ..utils.llm_field_collector import (
    AI_CHANNEL,
    RULE_CHANNEL,
    collect_fields,
    collect_fields_by_rules,
    config_bool,
    get_channel_output_dir,
    get_enabled_collect_channels,
    list_models,
    migrate_legacy_output_into_rule_dir,
    parse_fields_text,
    prepare_output_dir,
    refine_rule_prompt,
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

    def refineRules(self, configDict):
        try:
            llm_info = self._get_llm_info(configDict)
            fields_text = (configDict.get("collect.fields") or "").strip()
            rule_text = (configDict.get("llm.systemPrompt") or "").strip()
            if not llm_info["base_url"]:
                return "[Error] 请先填写大模型接口地址。"
            if not llm_info["model"]:
                return "[Error] 请先填写模型名。"
            if not fields_text:
                return "[Error] 请先填写采集字段。"
            if not rule_text:
                return "[Error] 请先在采集规则框里输入要求。"
        except Exception as exc:
            return f"[Error] {exc}"
        threadRun(self._refine_rules_task, llm_info, fields_text, rule_text)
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
        channels = get_enabled_collect_channels(configDict)
        if not channels:
            return ""
        migrate_legacy_output_into_rule_dir(configDict)
        paths = []
        for channel in channels:
            output_dir = get_channel_output_dir(configDict, channel)
            info = prepare_output_dir(
                output_dir,
                configDict.get("collect.fields", ""),
                configDict.get("collect.saveMode", "both"),
                config_bool(configDict.get("collect.includeOcrText"), True),
            )
            paths.append(f"{channel}: {info['dir']}")
        return "\n".join(paths)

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
        channels = get_enabled_collect_channels(configDict)
        if not channels:
            raise ValueError("请至少开启“规则采集”或“AI采集”中的一个通道。")
        if AI_CHANNEL in channels and not llm_info["base_url"]:
            raise ValueError("请先填写大模型接口地址。")
        if AI_CHANNEL in channels and not llm_info["model"]:
            raise ValueError("请先填写模型名。")
        fields_text = (configDict.get("collect.fields") or "").strip()
        if not fields_text:
            raise ValueError("请先填写采集字段。")
        migrate_legacy_output_into_rule_dir(configDict)
        for channel in channels:
            prepare_output_dir(
                get_channel_output_dir(configDict, channel),
                fields_text,
                configDict.get("collect.saveMode", "both"),
                config_bool(configDict.get("collect.includeOcrText"), True),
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

    def _refine_rules_task(self, llm_info, fields_text, rule_text):
        try:
            result = refine_rule_prompt(
                llm_info["base_url"],
                llm_info["api_key"],
                llm_info["model"],
                fields_text,
                rule_text,
                llm_info["timeout_sec"],
                llm_info["temperature"],
            )
            payload = {
                "ok": True,
                "rules": result["rules"],
                "rawContent": result["raw_content"],
                "message": "采集规则已整理，可直接用于规则采集和AI采集。",
            }
        except Exception as exc:
            payload = {"ok": False, "rules": "", "rawContent": "", "message": str(exc)}
        self.callQmlInMain("onRulesRefined", payload)

    def _collect_task(self, source_items, configDict):
        total = len(source_items)
        channels = get_enabled_collect_channels(configDict)
        total_jobs = total * len(channels)
        success_count = 0
        last_message = ""
        self.callQmlInMain("onCollectBatchStart", total_jobs)
        llm_info = self._get_llm_info(configDict)
        save_mode = configDict.get("collect.saveMode", "both")
        file_prefix = configDict.get("collect.filePrefix", "")
        include_ocr_text = config_bool(configDict.get("collect.includeOcrText"), True)
        fields_text = configDict.get("collect.fields", "")
        rule_prompt = configDict.get("llm.systemPrompt", "") or ""
        channel_outputs = {}
        for channel in channels:
            output_info = prepare_output_dir(
                get_channel_output_dir(configDict, channel),
                fields_text,
                save_mode,
                include_ocr_text,
            )
            channel_outputs[channel] = output_info
            write_last_run(
                output_info["dir"],
                {
                    "status": "running",
                    "message": f"开始{channel}采集，共 {total} 项。",
                    "total": total,
                    "success_count": 0,
                    "channel": channel,
                    "paths": output_info,
                },
            )

        for index, source in enumerate(source_items, start=1):
            try:
                text_info = self._read_source_text(source, configDict)
            except Exception as exc:
                logger.error("FieldCollector read source failed.", exc_info=True, stack_info=True)
                last_message = str(exc)
                for channel in channels:
                    output_info = channel_outputs[channel]
                    resolved_output_dir = output_info["dir"]
                    payload = {
                        "ok": False,
                        "index": (index - 1) * len(channels) + channels.index(channel) + 1,
                        "total": total_jobs,
                        "outputDir": resolved_output_dir,
                        "channel": channel,
                        "fields": [],
                        "row": {},
                        "rawContent": "",
                        "ocr": {"code": 0, "text": "", "raw": {}},
                        "source": {
                            "imgID": source.get("imgID", ""),
                            "imgPath": source.get("imgPath", ""),
                            "type": source.get("source_type", ""),
                            "label": source.get("source_label", ""),
                        },
                        "sourceLabel": source.get("source_label", ""),
                        "message": last_message,
                    }
                    try:
                        error_path = save_error_record(
                            resolved_output_dir,
                            file_prefix,
                            time.time(),
                            payload["sourceLabel"],
                            payload["message"],
                            "",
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
                                "channel": channel,
                                "source": payload.get("source", {}),
                                "paths": saved_paths,
                            },
                        )
                        payload["savedPaths"] = saved_paths
                    except Exception as save_exc:
                        payload["savedPaths"] = {}
                        payload["message"] = f"{payload['message']}；同时写入错误记录失败：{save_exc}"
                    self.callQmlInMain("onCollectResult", payload)
                continue

            source_payload = {
                "imgID": source.get("imgID", ""),
                "imgPath": source.get("imgPath", ""),
                "type": source.get("source_type", ""),
                "label": source.get("source_label", ""),
            }
            ocr_text = text_info["ocr"]["text"]
            timestamp = text_info["timestamp"]

            for channel_index, channel in enumerate(channels, start=1):
                output_info = channel_outputs[channel]
                resolved_output_dir = output_info["dir"]
                payload = {
                    "ok": False,
                    "index": (index - 1) * len(channels) + channel_index,
                    "total": total_jobs,
                    "outputDir": resolved_output_dir,
                    "channel": channel,
                    "ocr": text_info["ocr"],
                    "source": source_payload,
                    "sourceLabel": source.get("source_label", ""),
                }
                try:
                    collect_res = self._extract_fields(
                        llm_info,
                        fields_text,
                        ocr_text,
                        channel,
                        rule_prompt,
                    )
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
                        collect_res.get("channel", channel),
                    )
                    saved_paths["details"] = save_detail_record(
                        resolved_output_dir,
                        {
                            "channel": collect_res.get("channel", channel),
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
                            "channel": collect_res.get("channel", channel),
                            "model": collect_res["model"],
                            "source": payload["source"],
                            "fields": collect_res["fields"],
                            "paths": saved_paths,
                        },
                    )
                    payload["ok"] = True
                    payload["timestamp"] = timestamp
                    payload["channel"] = collect_res.get("channel", channel)
                    payload["model"] = collect_res["model"]
                    payload["fields"] = collect_res["fields"]
                    payload["row"] = collect_res["row"]
                    payload["rawContent"] = collect_res["raw_content"]
                    payload["savedPaths"] = saved_paths
                    payload["message"] = f"{channel}采集完成，已写入 records.csv。"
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
                                "channel": channel,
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
                "ok": success_count == total_jobs and total_jobs > 0,
                "successCount": success_count,
                "total": total_jobs,
                "message": last_message,
            },
        )

    def _save_sample_task(self, configDict):
        channels = get_enabled_collect_channels(configDict) or [RULE_CHANNEL]
        self.callQmlInMain("onCollectBatchStart", len(channels))
        save_mode = configDict.get("collect.saveMode", "both")
        file_prefix = configDict.get("collect.filePrefix", "")
        include_ocr_text = config_bool(configDict.get("collect.includeOcrText"), True)
        fields_text = configDict.get("collect.fields", "")
        migrate_legacy_output_into_rule_dir(configDict)
        success_count = 0
        last_message = ""
        for index, channel in enumerate(channels, start=1):
            output_dir = get_channel_output_dir(configDict, channel)
            resolved_output_dir = resolve_output_dir(output_dir)
            payload = {
                "ok": False,
                "index": index,
                "total": len(channels),
                "outputDir": resolved_output_dir,
                "channel": channel,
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
                    channel,
                    f"{channel}测试写入",
                )
                payload["ok"] = True
                payload["model"] = f"{channel}测试写入"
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
                payload["rawContent"] = f"{channel}测试样例，无需调用模型。"
                payload["savedPaths"] = paths
                payload["message"] = f"{channel}测试样例已写入 records.csv。"
                success_count += 1
                last_message = payload["message"]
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
                last_message = payload["message"]
            self.callQmlInMain("onCollectResult", payload)
        summary = {
            "ok": success_count == len(channels) and len(channels) > 0,
            "successCount": success_count,
            "total": len(channels),
            "message": last_message,
        }
        self.callQmlInMain("onCollectBatchEnd", summary)

    def _extract_fields(self, llm_info, fields_text, ocr_text, channel, rule_prompt=""):
        if channel == RULE_CHANNEL:
            return collect_fields_by_rules(fields_text, ocr_text, rule_prompt)
        if not llm_info["base_url"]:
            raise ValueError("请先填写大模型接口地址。")
        if not llm_info["model"]:
            raise ValueError("请先填写模型名。")
        return collect_fields(
            llm_info["base_url"],
            llm_info["api_key"],
            llm_info["model"],
            fields_text,
            ocr_text,
            llm_info["timeout_sec"],
            llm_info["temperature"],
            rule_prompt or llm_info["system_prompt"],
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
