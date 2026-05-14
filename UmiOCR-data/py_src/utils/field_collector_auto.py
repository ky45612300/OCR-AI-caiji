import os
import re
import time
from typing import Dict

try:
    from umi_log import logger
except Exception:
    import logging

    logger = logging.getLogger(__name__)

from .llm_field_collector import (
    AI_CHANNEL,
    RULE_CHANNEL,
    collect_fields,
    collect_fields_by_rules,
    config_bool,
    get_channel_output_dir,
    get_enabled_collect_channels,
    migrate_legacy_output_into_rule_dir,
    prepare_output_dir,
    save_detail_record,
    save_error_record,
    save_record,
    write_last_run,
)


DEFAULT_FIELDS = "公司名称\n姓名/法人|联系人姓名或法定代表人\n电话\n邮箱\n地址"


def _decode_qsettings_value(value: str) -> str:
    value = (value or "").strip()
    value = re.sub(
        r"\\x([0-9a-fA-F]{2,6})",
        lambda match: chr(int(match.group(1), 16)),
        value,
    )
    value = value.replace("\\n", "\n").replace("\\t", "\t")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    return value


def _read_field_collector_settings(settings_path: str = "") -> Dict:
    settings_path = settings_path or os.path.abspath("./.settings")
    config = {}
    if not os.path.exists(settings_path):
        return config

    current_section = ""
    with open(settings_path, "r", encoding="utf-8", errors="replace") as file:
        for raw_line in file:
            line = raw_line.strip()
            if not line or line.startswith(";") or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                current_section = line[1:-1]
                continue
            if current_section != "FieldCollector" or "=" not in line:
                continue
            key, value = line.split("=", 1)
            config[key.strip()] = _decode_qsettings_value(value)
    return config


def _setting_bool(value, default=False) -> bool:
    return config_bool(value, default)


def _build_auto_config(settings_path: str = "") -> Dict:
    saved = _read_field_collector_settings(settings_path)
    extract_mode = saved.get("collect.extractMode") or "rules_first"
    default_enable_rules = extract_mode != "llm_only"
    default_enable_ai = extract_mode == "llm_only"
    return {
        "collect.fields": saved.get("collect.fields") or DEFAULT_FIELDS,
        "collect.outputDir": saved.get("collect.outputDir") or "./field_collector_output",
        "collect.rulesOutputDir": saved.get("collect.rulesOutputDir") or "",
        "collect.aiOutputDir": saved.get("collect.aiOutputDir") or "",
        "collect.enableRules": _setting_bool(
            saved.get("collect.enableRules"),
            default_enable_rules,
        ),
        "collect.enableAI": _setting_bool(saved.get("collect.enableAI"), default_enable_ai),
        "collect.saveMode": saved.get("collect.saveMode") or "csv",
        "collect.filePrefix": saved.get("collect.filePrefix") or "field_collect",
        "collect.includeOcrText": _setting_bool(saved.get("collect.includeOcrText"), True),
        "llm.baseUrl": saved.get("llm.baseUrl") or "",
        "llm.apiKey": saved.get("llm.apiKey") or "",
        "llm.model": saved.get("llm.model") or "",
        "llm.timeoutSec": saved.get("llm.timeoutSec") or "30",
        "llm.temperature": saved.get("llm.temperature") or "0",
        "llm.systemPrompt": saved.get("llm.systemPrompt") or "",
    }


def _collect_by_channel(config: Dict, channel: str, fields_text: str, ocr_text: str) -> Dict:
    if channel == RULE_CHANNEL:
        return collect_fields_by_rules(fields_text, ocr_text, config.get("llm.systemPrompt", ""))
    if not (config.get("llm.baseUrl") or "").strip():
        raise ValueError("AI采集已开启，但未填写大模型接口地址。")
    if not (config.get("llm.model") or "").strip():
        raise ValueError("AI采集已开启，但未填写模型名。")
    return collect_fields(
        config.get("llm.baseUrl", ""),
        config.get("llm.apiKey", ""),
        config.get("llm.model", ""),
        fields_text,
        ocr_text,
        float(config.get("llm.timeoutSec") or 30),
        float(config.get("llm.temperature") or 0),
        config.get("llm.systemPrompt", ""),
    )


def auto_collect_ocr_text(ocr_text: str, source_label: str = "screenshot-ocr") -> Dict:
    ocr_text = (ocr_text or "").strip()
    if not ocr_text:
        return {"ok": False, "message": "OCR 文本为空，跳过自动采集。"}

    config = _build_auto_config()
    fields_text = config["collect.fields"]
    save_mode = config["collect.saveMode"]
    file_prefix = config["collect.filePrefix"]
    include_ocr_text = config["collect.includeOcrText"]
    channels = get_enabled_collect_channels(config)
    if not channels:
        return {"ok": False, "message": "字段采集通道未开启，跳过自动采集。"}
    migrate_legacy_output_into_rule_dir(config)

    results = []
    errors = []
    saved_paths_by_channel = {}
    fields_by_channel = {}
    try:
        for channel in channels:
            resolved_info = prepare_output_dir(
                get_channel_output_dir(config, channel),
                fields_text,
                save_mode,
                include_ocr_text,
            )
            resolved_output_dir = resolved_info["dir"]
            try:
                collect_res = _collect_by_channel(config, channel, fields_text, ocr_text)
                timestamp = time.time()
                saved_paths = save_record(
                    resolved_output_dir,
                    file_prefix,
                    save_mode,
                    timestamp,
                    collect_res["model"],
                    source_label,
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
                        "source": source_label,
                        "ocr_text": ocr_text,
                        "fields": collect_res["fields"],
                        "row": collect_res["row"],
                        "raw_content": collect_res["raw_content"],
                        "raw_response": collect_res.get("raw_response", {}),
                        "match_count": collect_res.get("match_count", None),
                        "trigger": "screenshot_ocr_auto",
                    },
                )
                saved_paths["last_run"] = write_last_run(
                    resolved_output_dir,
                    {
                        "status": "success",
                        "message": f"截图OCR完成后已自动{channel}采集，并写入 records.csv。",
                        "channel": collect_res.get("channel", channel),
                        "model": collect_res["model"],
                        "source": source_label,
                        "fields": collect_res["fields"],
                        "paths": saved_paths,
                        "trigger": "screenshot_ocr_auto",
                    },
                )
                results.append(
                    {
                        "channel": channel,
                        "outputDir": resolved_output_dir,
                        "savedPaths": saved_paths,
                        "fields": collect_res["fields"],
                    }
                )
                saved_paths_by_channel[channel] = saved_paths
                fields_by_channel[channel] = collect_res["fields"]
            except Exception as exc:
                logger.error(
                    "FieldCollector auto collect from ScreenshotOCR failed.",
                    exc_info=True,
                )
                error_path = save_error_record(
                    resolved_output_dir,
                    file_prefix,
                    time.time(),
                    source_label,
                    f"截图OCR自动{channel}采集失败：{exc}",
                    ocr_text,
                )
                last_run_path = write_last_run(
                    resolved_output_dir,
                    {
                        "status": "error",
                        "message": f"截图OCR自动{channel}采集失败：{exc}",
                        "channel": channel,
                        "source": source_label,
                        "paths": {"error": error_path},
                        "trigger": "screenshot_ocr_auto",
                    },
                )
                errors.append(
                    {
                        "channel": channel,
                        "message": str(exc),
                        "outputDir": resolved_output_dir,
                        "savedPaths": {"error": error_path, "last_run": last_run_path},
                    }
                )
        if not results:
            return {
                "ok": False,
                "message": "；".join([item["message"] for item in errors]) or "自动采集失败。",
                "results": results,
                "errors": errors,
            }
        return {
            "ok": True,
            "message": f"截图OCR已自动采集：{len(results)}/{len(channels)} 个通道成功。",
            "outputDir": "\n".join([f"{item['channel']}: {item['outputDir']}" for item in results]),
            "savedPaths": saved_paths_by_channel,
            "fields": fields_by_channel,
            "results": results,
            "errors": errors,
        }
    except Exception as exc:
        logger.error("FieldCollector auto collect from ScreenshotOCR failed.", exc_info=True)
        return {
            "ok": False,
            "message": str(exc),
            "savedPaths": {},
        }
