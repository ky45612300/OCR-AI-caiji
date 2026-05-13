import os
import time

from umi_log import logger
from .page import Page
from ..image_controller.image_provider import PixmapProvider
from ..mission.mission_ocr import MissionOCR
from ..utils.llm_field_collector import (
    collect_fields,
    list_models,
    resolve_output_dir,
    save_error_record,
    save_record,
    test_connection,
)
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

    def resolveOutputDir(self, configDict):
        path = resolve_output_dir(configDict.get("collect.outputDir", ""))
        os.makedirs(path, exist_ok=True)
        return path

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
        if not llm_info["base_url"]:
            raise ValueError("请先填写大模型接口地址。")
        if not llm_info["model"]:
            raise ValueError("请先填写模型名。")
        fields_text = (configDict.get("collect.fields") or "").strip()
        if not fields_text:
            raise ValueError("请先填写采集字段。")
        os.makedirs(resolve_output_dir(configDict.get("collect.outputDir", "")), exist_ok=True)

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
                "message": f"共获取到 {len(result['models'])} 个模型。",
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
        resolved_output_dir = resolve_output_dir(output_dir)
        os.makedirs(resolved_output_dir, exist_ok=True)

        for index, source in enumerate(source_items, start=1):
            payload = {
                "ok": False,
                "index": index,
                "total": total,
                "outputDir": resolved_output_dir,
            }
            try:
                ocr_res = self._run_ocr(source, configDict)
                payload["ocr"] = {
                    "code": ocr_res.get("code", 0),
                    "text": getDataText(ocr_res["data"]) if ocr_res.get("code") == 100 else "",
                    "raw": ocr_res,
                }
                payload["source"] = {
                    "imgID": source.get("imgID", ""),
                    "imgPath": source.get("imgPath", ""),
                    "label": source.get("source_label", ""),
                }
                payload["sourceLabel"] = source.get("source_label", "")

                if ocr_res.get("code") != 100:
                    raise RuntimeError(
                        ocr_res.get("data")
                        or f"OCR 识别失败，状态码：{ocr_res.get('code', 0)}"
                    )

                ocr_text = payload["ocr"]["text"]
                collect_res = collect_fields(
                    llm_info["base_url"],
                    llm_info["api_key"],
                    llm_info["model"],
                    fields_text,
                    ocr_text,
                    llm_info["timeout_sec"],
                    llm_info["temperature"],
                    llm_info["system_prompt"],
                )
                timestamp = ocr_res.get("timestamp", time.time())
                saved_paths = save_record(
                    output_dir,
                    file_prefix,
                    save_mode,
                    timestamp,
                    collect_res["model"],
                    payload["sourceLabel"],
                    ocr_text,
                    collect_res["fields"],
                    include_ocr_text,
                )
                payload["ok"] = True
                payload["timestamp"] = timestamp
                payload["fields"] = collect_res["fields"]
                payload["row"] = collect_res["row"]
                payload["rawContent"] = collect_res["raw_content"]
                payload["savedPaths"] = saved_paths
                payload["message"] = "采集完成。"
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
                        output_dir,
                        file_prefix,
                        time.time(),
                        payload.get("sourceLabel", source.get("source_label", "")),
                        payload["message"],
                        payload.get("ocr", {}).get("text", ""),
                    )
                    payload["savedPaths"] = {"error": error_path}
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
