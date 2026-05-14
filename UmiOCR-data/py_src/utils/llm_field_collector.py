import csv
import json
import os
import re
import threading
from datetime import datetime
from typing import Dict, List, Tuple
from urllib import error, parse, request


_WRITE_LOCK = threading.Lock()
RECORDS_TXT_NAME = "records.txt"
RECORDS_CSV_NAME = "records.csv"
DETAILS_JSONL_NAME = "details.jsonl"
ERRORS_TXT_NAME = "errors.txt"
LAST_RUN_NAME = "last_run.json"
MAX_MODEL_LIST_SIZE = 80
RULE_CHANNEL = "规则"
AI_CHANNEL = "AI"
DEFAULT_BASE_OUTPUT_DIR = "./field_collector_output"
RULE_OUTPUT_SUBDIR = "规则采集"
AI_OUTPUT_SUBDIR = "AI采集"


PHONE_RE = re.compile(r"(?:(?:\+?86[-\s]?)?1[3-9]\d{9}|0\d{2,3}[-\s]?\d{7,8})")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


FIELD_ALIASES = {
    "company": ["公司名称", "企业名称", "商户名称", "门店名称", "名称"],
    "contact": ["法定代表人", "法人代表", "法人", "负责人", "经营者", "联系人", "姓名/法人", "姓名"],
    "phone": ["电话", "电话号码", "联系电话", "手机号", "手机"],
    "email": ["邮箱", "电子邮箱", "Email", "E-mail"],
    "address": ["地址", "联系地址", "公司地址", "经营地址", "注册地址"],
}

FIELD_KIND_NAMES = {
    "company": "公司名称",
    "contact": "姓名/法人",
    "phone": "电话",
    "email": "邮箱",
    "address": "地址",
}

DEFAULT_FIELD_TRUNCATE_WORDS = {
    "company": ["小微企业", "微型企业", "存续", "在业", "开业", "正常", "经营异常"],
    "contact": ["电话", "邮箱", "地址", "注册资本", "成立日期", "统一社会信用代码"],
    "address": ["风险扫描", "自身风险", "关联风险", "统一社会信用代码"],
}

DEFAULT_FIELD_REMOVE_WORDS = {
    "company": ["小微企业", "微型企业", "存续", "在业", "开业", "正常", "经营异常", "更多"],
    "address": ["风险扫描", "自身风险", "关联风险"],
    "generic": ["复制", "查看", "详情"],
}

RULE_SECTION_ALIASES = {
    "aliases": ["字段别名", "别名", "标签别名", "字段标签"],
    "remove": ["字段清洗", "清洗规则", "去除词", "删除词", "清理词"],
    "truncate": ["截断关键词", "截断词", "截止词", "停止词", "遇到以下词截断"],
}


def config_bool(value, default=False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def get_enabled_collect_channels(config: Dict) -> List[str]:
    has_new_switches = (
        "collect.enableRules" in config
        or "collect.enableAI" in config
    )
    if has_new_switches:
        rules_enabled = config_bool(config.get("collect.enableRules"), True)
        ai_enabled = config_bool(config.get("collect.enableAI"), False)
    else:
        extract_mode = (config.get("collect.extractMode") or "rules_first").strip()
        rules_enabled = extract_mode != "llm_only"
        ai_enabled = extract_mode == "llm_only"

    channels = []
    if rules_enabled:
        channels.append(RULE_CHANNEL)
    if ai_enabled:
        channels.append(AI_CHANNEL)
    return channels


def _same_config_path(left: str, right: str) -> bool:
    left = (left or "").strip().replace("\\", "/").rstrip("/")
    right = (right or "").strip().replace("\\", "/").rstrip("/")
    return left.lower() == right.lower()


def _same_resolved_output_dir(left: str, right: str) -> bool:
    try:
        return _same_config_path(resolve_output_dir(left), resolve_output_dir(right))
    except Exception:
        return _same_config_path(left, right)


def _strip_channel_subdir(path: str) -> str:
    output_dir = resolve_output_dir(path)
    if os.path.basename(output_dir) in (RULE_OUTPUT_SUBDIR, AI_OUTPUT_SUBDIR):
        return os.path.dirname(output_dir)
    return output_dir


def _channel_candidate_output_dir(config: Dict, channel: str) -> str:
    base_dir = (
        config.get("collect.outputDir")
        or config.get("collect.baseOutputDir")
        or DEFAULT_BASE_OUTPUT_DIR
    )
    base_dir = _strip_channel_subdir(base_dir)
    if channel == AI_CHANNEL:
        configured = config.get("collect.aiOutputDir") or ""
        sub_dir = AI_OUTPUT_SUBDIR
    else:
        configured = config.get("collect.rulesOutputDir") or ""
        sub_dir = RULE_OUTPUT_SUBDIR

    default_channel_dir = f"{DEFAULT_BASE_OUTPUT_DIR}/{sub_dir}"
    if configured and not _same_config_path(configured, default_channel_dir):
        return configured.strip()
    return os.path.join(base_dir, sub_dir)


def _shared_channel_root(config: Dict) -> str:
    channels = get_enabled_collect_channels(config)
    if RULE_CHANNEL not in channels or AI_CHANNEL not in channels:
        return ""
    rules_dir = _channel_candidate_output_dir(config, RULE_CHANNEL)
    ai_dir = _channel_candidate_output_dir(config, AI_CHANNEL)
    rules_root = _strip_channel_subdir(rules_dir)
    ai_root = _strip_channel_subdir(ai_dir)
    if _same_resolved_output_dir(rules_root, ai_root):
        return rules_root
    return ""


def get_channel_output_dir(config: Dict, channel: str) -> str:
    if channel == AI_CHANNEL:
        sub_dir = AI_OUTPUT_SUBDIR
    else:
        sub_dir = RULE_OUTPUT_SUBDIR

    shared_root = _shared_channel_root(config)
    if shared_root:
        return os.path.join(shared_root, sub_dir)
    return _channel_candidate_output_dir(config, channel)


def normalize_base_url(base_url: str) -> str:
    base_url = (base_url or "").strip()
    if not base_url:
        raise ValueError("请先填写大模型接口地址。")
    if "://" not in base_url:
        base_url = f"https://{base_url}"
    return base_url.rstrip("/")


def parse_fields_text(fields_text: str) -> List[Dict[str, str]]:
    fields = []
    used_names = set()
    for raw_line in (fields_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        name = line
        description = ""
        for sep in ("|", "=", "：", ":"):
            if sep in line:
                left, right = line.split(sep, 1)
                if left.strip():
                    name = left.strip()
                    description = right.strip()
                    break
        if not name or name in used_names:
            continue
        used_names.add(name)
        fields.append({"name": name, "description": description})
    if not fields:
        raise ValueError("请至少填写一个采集字段。")
    return fields


def _split_rule_words(value: str) -> List[str]:
    words = []
    for part in re.split(r"[,，、;；|/\n]+", value or ""):
        word = part.strip(" \t　-:：")
        if word:
            words.append(word)
    return words


def _field_key_from_text(text: str) -> str:
    text = (text or "").strip()
    for kind, display in FIELD_KIND_NAMES.items():
        if text == kind or text == display:
            return kind
    if any(word in text for word in ("公司", "企业", "商户", "门店", "名称")):
        return "company"
    if any(word in text for word in ("姓名", "法人", "负责人", "经营者", "联系人")):
        return "contact"
    if any(word in text for word in ("电话", "手机")):
        return "phone"
    if any(word in text for word in ("邮箱", "邮件")) or "mail" in text.lower():
        return "email"
    if any(word in text for word in ("地址", "住址")):
        return "address"
    return text


def _detect_rule_section(line: str) -> str:
    normalized = line.strip(" \t　#-[]【】")
    normalized = normalized.rstrip(":：")
    for section, aliases in RULE_SECTION_ALIASES.items():
        if any(alias in normalized for alias in aliases):
            return section
    return ""


def parse_rule_prompt(rule_prompt: str) -> Dict:
    rules = {
        "aliases": {},
        "remove": {},
        "truncate": {},
        "raw": (rule_prompt or "").strip(),
    }
    current_section = ""
    for raw_line in (rule_prompt or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        section = _detect_rule_section(line)
        if section:
            current_section = section
            continue
        if not current_section:
            continue
        cleaned = line.lstrip("-*• 　")
        if not cleaned:
            continue
        match = re.match(r"([^:：=|]+)\s*[:：=|]\s*(.+)$", cleaned)
        if not match:
            continue
        field_key = _field_key_from_text(match.group(1))
        words = _split_rule_words(match.group(2))
        if not words:
            continue
        rules[current_section].setdefault(field_key, [])
        for word in words:
            if word not in rules[current_section][field_key]:
                rules[current_section][field_key].append(word)
    return rules


def _extend_unique(base: List[str], extra: List[str]) -> List[str]:
    result = list(base or [])
    for item in extra or []:
        if item and item not in result:
            result.append(item)
    return result


def _rules_for_kind(rules: Dict, section: str, kind: str) -> List[str]:
    values = []
    section_rules = (rules or {}).get(section, {})
    values.extend(section_rules.get(kind, []))
    values.extend(section_rules.get(FIELD_KIND_NAMES.get(kind, ""), []))
    values.extend(section_rules.get("generic", []))
    return values


def normalize_rule_prompt(rule_prompt: str) -> str:
    parsed = parse_rule_prompt(rule_prompt)
    raw = parsed.get("raw", "")
    if not raw:
        return ""
    sections = []
    for section, title in (
        ("aliases", "字段别名"),
        ("truncate", "截断关键词"),
        ("remove", "字段清洗"),
    ):
        lines = []
        for kind, display in FIELD_KIND_NAMES.items():
            words = parsed.get(section, {}).get(kind, [])
            if words:
                lines.append(f"- {display}: {'、'.join(words)}")
        if lines:
            sections.append(title + ":\n" + "\n".join(lines))
    return "\n\n".join(sections) if sections else raw


def _build_headers(api_key: str) -> Dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "Umi-OCR Field Collector",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _request_json(
    base_url: str,
    path: str,
    api_key: str = "",
    body: Dict = None,
    timeout_sec: float = 30,
) -> Dict:
    url = normalize_base_url(base_url) + path
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = request.Request(url, data=data, headers=_build_headers(api_key))
    if body is None:
        req.method = "GET"
    else:
        req.method = "POST"
    try:
        with request.urlopen(req, timeout=timeout_sec) as resp:
            text = resp.read().decode("utf-8")
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except error.URLError as exc:
        raise RuntimeError(f"网络连接失败：{exc}") from exc
    try:
        return json.loads(text) if text else {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"接口返回的不是合法 JSON：{text[:300]}") from exc


def list_models(base_url: str, api_key: str = "", timeout_sec: float = 30) -> Dict:
    payload = _request_json(base_url, "/models", api_key, None, timeout_sec)
    models = []
    for item in payload.get("data", []):
        model_id = item.get("id")
        if model_id:
            models.append(model_id)
    all_models = _sort_models_for_display(models)
    models = _filter_chat_models_for_display(all_models)
    if not models:
        models = all_models
    return {
        "models": models[:MAX_MODEL_LIST_SIZE],
        "all_models": all_models,
        "raw": payload,
    }


def _filter_chat_models_for_display(models: List[str]) -> List[str]:
    noisy_words = [
        "audio",
        "bge-",
        "codex-mini",
        "dall",
        "diffusion",
        "embed",
        "embedding",
        "image",
        "moderation",
        "rerank",
        "speech",
        "stt",
        "tts",
        "whisper",
    ]
    filtered = []
    for model in models:
        text = model.lower()
        if any(word in text for word in noisy_words):
            continue
        filtered.append(model)
    return filtered


def _sort_models_for_display(models: List[str]) -> List[str]:
    priority_words = [
        "gpt-5.1",
        "gpt-5",
        "gpt-4.1",
        "gpt-4o",
        "gpt-4",
        "o4",
        "o3",
        "gpt",
        "claude",
        "deepseek",
        "qwen",
        "gemini",
        "grok",
        "kimi",
        "moonshot",
        "glm",
    ]

    def sort_key(model: str):
        text = model.lower()
        priority = len(priority_words)
        for index, word in enumerate(priority_words):
            if word in text:
                priority = index
                break
        return (priority, text)

    return sorted(set(models), key=sort_key)


def _get_message_content(payload: Dict) -> str:
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(item.get("text", ""))
        return "\n".join(texts).strip()
    return str(content)


def _chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: List[Dict[str, str]],
    timeout_sec: float = 30,
    temperature: float = 0,
) -> Dict:
    if not (model or "").strip():
        raise ValueError("请先填写模型名。")
    body = {
        "model": model.strip(),
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 1024,
    }
    return _request_json(base_url, "/chat/completions", api_key, body, timeout_sec)


def test_connection(
    base_url: str,
    api_key: str = "",
    timeout_sec: float = 30,
    model: str = "",
) -> Dict:
    model_info = list_models(base_url, api_key, timeout_sec)
    selected_model = (model or "").strip()
    if not selected_model and model_info["models"]:
        selected_model = model_info["models"][0]
    if not selected_model:
        return {
            "ok": True,
            "models": model_info["models"],
            "model": "",
            "message": "模型列表拉取成功，但没有可用于测试的模型。",
        }
    completion = _chat_completion(
        base_url,
        api_key,
        selected_model,
        [{"role": "user", "content": "Reply with OK."}],
        timeout_sec,
        0,
    )
    content = _get_message_content(completion).strip()
    return {
        "ok": True,
        "models": model_info["models"],
        "model": selected_model,
        "message": content or "连接成功。",
    }


def _find_json_object_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("模型没有返回可解析内容。")
    fence_start = text.find("```")
    if fence_start >= 0:
        fence_end = text.find("```", fence_start + 3)
        if fence_end > fence_start:
            fenced = text[fence_start + 3 : fence_end].strip()
            if fenced.startswith("json"):
                fenced = fenced[4:].strip()
            text = fenced
    start = text.find("{")
    if start < 0:
        raise ValueError("模型返回中没有找到 JSON 对象。")
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        ch = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    raise ValueError("模型返回中的 JSON 对象不完整。")


def collect_fields(
    base_url: str,
    api_key: str,
    model: str,
    fields_text: str,
    ocr_text: str,
    timeout_sec: float = 30,
    temperature: float = 0,
    system_prompt: str = "",
) -> Dict:
    fields = parse_fields_text(fields_text)
    ocr_text = (ocr_text or "").strip()
    if not ocr_text:
        raise ValueError("OCR 文本为空，无法进行字段采集。")

    fields_desc = []
    for field in fields:
        desc = f"：{field['description']}" if field["description"] else ""
        fields_desc.append(f"- {field['name']}{desc}")
    default_system_prompt = (
        "你是一个严格的信息抽取助手。"
        "只允许根据用户提供的 OCR 文本提取信息。"
        "必须只返回 JSON 对象，不能输出解释、Markdown 或代码块以外的内容。"
        "如果某个字段无法确定，填空字符串。"
    )
    if (system_prompt or "").strip():
        default_system_prompt += "\n额外要求：\n" + system_prompt.strip()

    user_prompt = (
        "请从下面 OCR 文本中提取字段，并仅返回一个 JSON 对象。\n\n"
        "字段列表：\n"
        f"{os.linesep.join(fields_desc)}\n\n"
        "OCR 文本：\n"
        "<<<OCR>>>\n"
        f"{ocr_text}\n"
        "<<<OCR_END>>>"
    )
    completion = _chat_completion(
        base_url,
        api_key,
        model,
        [
            {"role": "system", "content": default_system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        timeout_sec,
        temperature,
    )
    raw_content = _get_message_content(completion)
    json_text = _find_json_object_text(raw_content)
    parsed = json.loads(json_text)
    if not isinstance(parsed, dict):
        raise ValueError("模型返回的 JSON 不是对象。")
    field_items = []
    row = {}
    for field in fields:
        value = parsed.get(field["name"], "")
        if value is None:
            value = ""
        elif isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        else:
            value = str(value)
        row[field["name"]] = value
        field_items.append(
            {
                "name": field["name"],
                "description": field["description"],
                "value": value,
            }
        )
    return {
        "channel": "AI",
        "model": model,
        "fields": field_items,
        "row": row,
        "raw_content": raw_content,
        "raw_response": completion,
    }


def refine_rule_prompt(
    base_url: str,
    api_key: str,
    model: str,
    fields_text: str,
    user_rule_text: str,
    timeout_sec: float = 30,
    temperature: float = 0,
) -> Dict:
    fields = parse_fields_text(fields_text)
    user_rule_text = (user_rule_text or "").strip()
    if not user_rule_text:
        raise ValueError("请先在采集规则框里输入要求。")
    fields_desc = "\n".join([f"- {item['name']}" for item in fields])
    system_prompt = (
        "你是一个信息抽取规则整理助手。"
        "请把用户的自然语言要求整理成稳定、可执行的采集规则。"
        "只输出纯文本，不要 Markdown 代码块，不要解释。"
        "输出必须包含以下三类标题，没内容的类别可以省略：字段别名、截断关键词、字段清洗。"
        "每条规则格式固定为：- 字段名: 词1、词2、词3。"
        "字段名只能使用用户提供的字段列表。"
    )
    user_prompt = (
        "字段列表：\n"
        f"{fields_desc}\n\n"
        "用户输入的采集要求：\n"
        f"{user_rule_text}\n\n"
        "请整理成示例格式：\n"
        "字段别名:\n"
        "- 姓名/法人: 法定代表人、负责人、经营者\n"
        "截断关键词:\n"
        "- 地址: 风险扫描、统一社会信用代码\n"
        "字段清洗:\n"
        "- 公司名称: 小微企业、经营异常\n"
    )
    completion = _chat_completion(
        base_url,
        api_key,
        model,
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        timeout_sec,
        temperature,
    )
    raw_content = _get_message_content(completion).strip()
    return {
        "rules": normalize_rule_prompt(raw_content),
        "raw_content": raw_content,
        "raw_response": completion,
    }


def _normalize_lines(text: str) -> List[str]:
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for raw_line in normalized.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip(" \t　")
        if line:
            lines.append(line)
    return lines


def _clean_value(value: str, remove_words: List[str] = None, truncate_words: List[str] = None) -> str:
    value = (value or "").strip(" \t　:：,，;；")
    for word in truncate_words or []:
        if word and word in value:
            value = value.split(word, 1)[0]
    for word in remove_words or []:
        if word:
            value = value.replace(word, "")
    value = re.sub(r"\s*更多\d*\s*$", "", value)
    value = re.sub(r"\s*(复制|查看|详情)\s*$", "", value)
    return value.strip(" \t　:：,，;；")


def _label_value(
    lines: List[str],
    labels: List[str],
    remove_words: List[str] = None,
    truncate_words: List[str] = None,
) -> str:
    joined = "\n".join(lines)
    for label in labels:
        pattern = re.compile(rf"{re.escape(label)}\s*[:：]\s*([^\n]+)")
        match = pattern.search(joined)
        if match:
            return _clean_value(match.group(1), remove_words, truncate_words)
    for line in lines:
        for label in labels:
            if line.startswith(label):
                value = line[len(label) :]
                value = value.lstrip(" \t　:：")
                if value:
                    return _clean_value(value, remove_words, truncate_words)
    return ""


def _detect_company(lines: List[str], rules: Dict = None) -> str:
    aliases = _extend_unique(FIELD_ALIASES["company"], _rules_for_kind(rules, "aliases", "company"))
    remove_words = _extend_unique(
        DEFAULT_FIELD_REMOVE_WORDS["company"],
        _rules_for_kind(rules, "remove", "company"),
    )
    truncate_words = _extend_unique(
        DEFAULT_FIELD_TRUNCATE_WORDS["company"],
        _rules_for_kind(rules, "truncate", "company"),
    )
    value = _label_value(lines, aliases, remove_words, truncate_words)
    if value:
        return _clean_company(value, rules)
    company_words = [
        "有限公司",
        "股份有限公司",
        "集团",
        "公司",
        "个体工商户",
        "工作室",
        "商行",
        "经营部",
        "服务部",
        "门店",
        "中心",
        "厂",
        "店",
    ]
    noise_words = ["法定代表人", "法人", "电话", "邮箱", "地址", "注册资本", "成立日期", "统一社会信用代码"]
    for line in lines:
        if any(word in line for word in noise_words):
            continue
        if any(word in line for word in company_words):
            return _clean_company(line, rules)
    return ""


def _clean_company(value: str, rules: Dict = None) -> str:
    remove_words = _extend_unique(
        DEFAULT_FIELD_REMOVE_WORDS["company"],
        _rules_for_kind(rules, "remove", "company"),
    )
    truncate_words = _extend_unique(
        DEFAULT_FIELD_TRUNCATE_WORDS["company"],
        _rules_for_kind(rules, "truncate", "company"),
    )
    return _clean_value(value, remove_words, truncate_words)


def _detect_contact(lines: List[str], rules: Dict = None) -> str:
    aliases = _extend_unique(FIELD_ALIASES["contact"], _rules_for_kind(rules, "aliases", "contact"))
    value = _label_value(
        lines,
        aliases,
        _rules_for_kind(rules, "remove", "contact"),
        _extend_unique(DEFAULT_FIELD_TRUNCATE_WORDS["contact"], _rules_for_kind(rules, "truncate", "contact")),
    )
    if not value:
        return ""
    value = re.split(r"\s+(?:电话|邮箱|地址|注册资本|成立日期|统一社会信用代码)\s*[:：]?", value, 1)[0]
    return _clean_value(value, _rules_for_kind(rules, "remove", "contact"))


def _detect_phone(text: str, lines: List[str]) -> str:
    for line in lines:
        if any(label in line for label in FIELD_ALIASES["phone"]):
            match = PHONE_RE.search(line)
            if match:
                return match.group(0)
    match = PHONE_RE.search(text or "")
    return match.group(0) if match else ""


def _detect_email(text: str) -> str:
    match = EMAIL_RE.search(text or "")
    return match.group(0) if match else ""


def _detect_address(lines: List[str], rules: Dict = None) -> str:
    aliases = _extend_unique(FIELD_ALIASES["address"], _rules_for_kind(rules, "aliases", "address"))
    remove_words = _extend_unique(
        DEFAULT_FIELD_REMOVE_WORDS["address"],
        _rules_for_kind(rules, "remove", "address"),
    )
    truncate_words = _extend_unique(
        DEFAULT_FIELD_TRUNCATE_WORDS["address"],
        _rules_for_kind(rules, "truncate", "address"),
    )
    value = _label_value(lines, aliases, remove_words, truncate_words)
    if value:
        return _clean_value(value, remove_words, truncate_words)
    address_words = [
        "省",
        "市",
        "区",
        "县",
        "镇",
        "乡",
        "街道",
        "路",
        "街",
        "号",
        "栋",
        "室",
        "村",
    ]
    for line in lines:
        if any(word in line for word in ["电话", "邮箱", "注册资本", "成立日期", "统一社会信用代码"]):
            continue
        if sum(1 for word in address_words if word in line) >= 2:
            return _clean_value(line, remove_words, truncate_words)
    return ""


def _field_kind(field_name: str) -> str:
    name = (field_name or "").lower()
    if any(word in field_name for word in ("公司", "企业", "商户", "门店")):
        return "company"
    if any(word in field_name for word in ("姓名", "法人", "联系人")):
        return "contact"
    if any(word in field_name for word in ("电话", "手机")):
        return "phone"
    if any(word in field_name for word in ("邮箱", "邮件")) or "mail" in name:
        return "email"
    if any(word in field_name for word in ("地址", "住址")):
        return "address"
    return "generic"


def collect_fields_by_rules(fields_text: str, ocr_text: str, rule_prompt: str = "") -> Dict:
    fields = parse_fields_text(fields_text)
    ocr_text = (ocr_text or "").strip()
    if not ocr_text:
        raise ValueError("OCR 文本为空，无法进行字段采集。")

    custom_rules = parse_rule_prompt(rule_prompt)
    lines = _normalize_lines(ocr_text)
    detected = {
        "company": _detect_company(lines, custom_rules),
        "contact": _detect_contact(lines, custom_rules),
        "phone": _detect_phone(ocr_text, lines),
        "email": _detect_email(ocr_text),
        "address": _detect_address(lines, custom_rules),
    }
    field_items = []
    row = {}
    match_count = 0
    for field in fields:
        kind = _field_kind(field["name"])
        if kind == "generic":
            value = _label_value(
                lines,
                [field["name"]],
                _rules_for_kind(custom_rules, "remove", kind),
                _rules_for_kind(custom_rules, "truncate", kind),
            )
        else:
            value = detected.get(kind, "")
        if value:
            match_count += 1
        row[field["name"]] = value
        field_items.append(
            {
                "name": field["name"],
                "description": field["description"],
                "value": value,
            }
        )
    raw_content = json.dumps(row, ensure_ascii=False)
    return {
        "channel": "规则",
        "model": "规则提取",
        "fields": field_items,
        "row": row,
        "raw_content": raw_content,
        "raw_response": {
            "rule_match_count": match_count,
            "applied_rules": {
                "aliases": custom_rules.get("aliases", {}),
                "remove": custom_rules.get("remove", {}),
                "truncate": custom_rules.get("truncate", {}),
            },
        },
        "match_count": match_count,
    }


def resolve_output_dir(output_dir: str) -> str:
    raw_dir = (output_dir or "").strip().strip('"').strip("'")
    raw_dir = raw_dir or "./field_collector_output"
    if raw_dir.startswith("file:"):
        parsed = parse.urlparse(raw_dir)
        if parsed.scheme == "file":
            raw_dir = parse.unquote(parsed.path or "")
            if os.name == "nt" and raw_dir.startswith("/") and len(raw_dir) > 2:
                if raw_dir[2] == ":":
                    raw_dir = raw_dir[1:]
    return os.path.abspath(os.path.expanduser(raw_dir))


def _unique_legacy_path(output_dir: str, filename: str) -> str:
    name, ext = os.path.splitext(filename)
    dt = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = os.path.join(output_dir, f"{name}_legacy_{dt}{ext}")
    index = 1
    while os.path.exists(candidate):
        candidate = os.path.join(output_dir, f"{name}_legacy_{dt}_{index}{ext}")
        index += 1
    return candidate


def _merge_text_file(src_path: str, dst_path: str) -> str:
    if not os.path.exists(src_path) or os.path.getsize(src_path) == 0:
        if os.path.exists(src_path):
            os.remove(src_path)
        return ""
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    if not os.path.exists(dst_path) or os.path.getsize(dst_path) == 0:
        os.replace(src_path, dst_path)
        return dst_path
    with open(src_path, "r", encoding="utf-8", errors="replace") as src_file:
        content = src_file.read()
    if content:
        with open(dst_path, "a", encoding="utf-8") as dst_file:
            dst_file.write("\n")
            dst_file.write(content)
    os.remove(src_path)
    return dst_path


def _merge_csv_file(src_path: str, dst_path: str) -> str:
    if not os.path.exists(src_path) or os.path.getsize(src_path) == 0:
        if os.path.exists(src_path):
            os.remove(src_path)
        return ""
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    if not os.path.exists(dst_path) or os.path.getsize(dst_path) == 0:
        os.replace(src_path, dst_path)
        return dst_path

    src_header = _read_csv_header(src_path)
    dst_header = _read_csv_header(dst_path)
    if src_header and src_header == dst_header:
        with open(src_path, "r", encoding="utf-8-sig", newline="") as src_file:
            rows = list(csv.DictReader(src_file))
        with open(dst_path, "a", encoding="utf-8", newline="") as dst_file:
            writer = csv.DictWriter(dst_file, fieldnames=dst_header)
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in dst_header})
        os.remove(src_path)
        return dst_path

    archive_path = _unique_legacy_path(os.path.dirname(dst_path), RECORDS_CSV_NAME)
    os.replace(src_path, archive_path)
    return archive_path


def migrate_legacy_output_into_rule_dir(config: Dict) -> Dict[str, str]:
    if RULE_CHANNEL not in get_enabled_collect_channels(config):
        return {}
    legacy_raw_dir = (
        config.get("collect.outputDir")
        or config.get("collect.baseOutputDir")
        or ""
    )
    if not legacy_raw_dir:
        return {}
    legacy_dir = resolve_output_dir(legacy_raw_dir)
    if os.path.basename(legacy_dir) in (RULE_OUTPUT_SUBDIR, AI_OUTPUT_SUBDIR):
        return {}
    if not os.path.isdir(legacy_dir):
        return {}

    rule_dir = resolve_output_dir(get_channel_output_dir(config, RULE_CHANNEL))
    if _same_config_path(legacy_dir, rule_dir):
        return {}

    legacy_files = {
        RECORDS_CSV_NAME: os.path.join(legacy_dir, RECORDS_CSV_NAME),
        RECORDS_TXT_NAME: os.path.join(legacy_dir, RECORDS_TXT_NAME),
        DETAILS_JSONL_NAME: os.path.join(legacy_dir, DETAILS_JSONL_NAME),
        ERRORS_TXT_NAME: os.path.join(legacy_dir, ERRORS_TXT_NAME),
        LAST_RUN_NAME: os.path.join(legacy_dir, LAST_RUN_NAME),
    }
    if not any(os.path.exists(path) for path in legacy_files.values()):
        return {}

    os.makedirs(rule_dir, exist_ok=True)
    migrated = {}
    with _WRITE_LOCK:
        csv_dst = os.path.join(rule_dir, RECORDS_CSV_NAME)
        txt_dst = os.path.join(rule_dir, RECORDS_TXT_NAME)
        details_dst = os.path.join(rule_dir, DETAILS_JSONL_NAME)
        errors_dst = os.path.join(rule_dir, ERRORS_TXT_NAME)
        last_run_dst = _unique_legacy_path(rule_dir, LAST_RUN_NAME)

        csv_result = _merge_csv_file(legacy_files[RECORDS_CSV_NAME], csv_dst)
        if csv_result:
            migrated["csv"] = csv_result
        txt_result = _merge_text_file(legacy_files[RECORDS_TXT_NAME], txt_dst)
        if txt_result:
            migrated["txt"] = txt_result
        details_result = _merge_text_file(legacy_files[DETAILS_JSONL_NAME], details_dst)
        if details_result:
            migrated["details"] = details_result
        errors_result = _merge_text_file(legacy_files[ERRORS_TXT_NAME], errors_dst)
        if errors_result:
            migrated["errors"] = errors_result
        if os.path.exists(legacy_files[LAST_RUN_NAME]):
            os.replace(legacy_files[LAST_RUN_NAME], last_run_dst)
            migrated["last_run"] = last_run_dst
    return migrated


def _safe_prefix(prefix: str) -> str:
    prefix = (prefix or "").strip() or "field_collect"
    cleaned = []
    for ch in prefix:
        if ch.isalnum() or ch in ("-", "_"):
            cleaned.append(ch)
        else:
            cleaned.append("_")
    return "".join(cleaned).strip("_") or "field_collect"


def _get_output_paths(
    output_dir: str,
    file_prefix: str,
    field_names: List[str],
    timestamp: float,
) -> Tuple[str, str]:
    txt_path = os.path.join(output_dir, RECORDS_TXT_NAME)
    csv_path = os.path.join(output_dir, RECORDS_CSV_NAME)
    return txt_path, csv_path


def _write_json_file(path: str, payload: Dict) -> None:
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def write_last_run(output_dir: str, payload: Dict) -> str:
    output_dir = resolve_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, LAST_RUN_NAME)
    body = dict(payload or {})
    body.setdefault("updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    body.setdefault("output_dir", output_dir)
    with _WRITE_LOCK:
        _write_json_file(path, body)
    return path


def _read_csv_header(path: str) -> List[str]:
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        try:
            return next(reader)
        except StopIteration:
            return []


def _write_csv_header(path: str, headers: List[str]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()


def _ensure_csv_header(path: str, headers: List[str]) -> str:
    old_header = _read_csv_header(path)
    if not old_header:
        _write_csv_header(path, headers)
        return ""
    if old_header == headers:
        return ""

    dt = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_path = os.path.join(os.path.dirname(path), f"records_{dt}.csv")
    os.replace(path, archive_path)
    _write_csv_header(path, headers)
    return archive_path


def _build_record_headers(field_names: List[str], include_ocr_text: bool) -> List[str]:
    return list(field_names)


def _record_channel(model: str, channel: str = "") -> str:
    if channel:
        return channel
    if model == "规则提取":
        return "规则"
    if model == "测试写入":
        return "测试"
    return "AI"


def _flatten_cell(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _excel_phone_text(value: str) -> str:
    value = _flatten_cell(value)
    if not value:
        return ""
    if PHONE_RE.fullmatch(value):
        return f'="{value}"'
    return value


def _format_field_cell(field_name: str, value: str) -> str:
    if _field_kind(field_name) == "phone":
        return _excel_phone_text(value)
    return _flatten_cell(value)


def prepare_output_dir(
    output_dir: str,
    fields_text: str = "",
    save_mode: str = "both",
    include_ocr_text: bool = True,
) -> Dict[str, str]:
    save_mode = (save_mode or "both").strip().lower()
    output_dir = resolve_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    paths = {
        "dir": output_dir,
        "last_run": os.path.join(output_dir, LAST_RUN_NAME),
        "details": os.path.join(output_dir, DETAILS_JSONL_NAME),
    }

    with _WRITE_LOCK:
        if save_mode in ("txt", "both"):
            txt_path = os.path.join(output_dir, RECORDS_TXT_NAME)
            if not os.path.exists(txt_path):
                with open(txt_path, "w", encoding="utf-8") as file:
                    file.write("")
            paths["txt"] = txt_path

        if save_mode in ("csv", "both"):
            csv_path = os.path.join(output_dir, RECORDS_CSV_NAME)
            try:
                field_names = [item["name"] for item in parse_fields_text(fields_text)]
            except Exception:
                field_names = ["公司名称", "姓名/法人", "电话", "邮箱", "地址"]
            _ensure_csv_header(csv_path, _build_record_headers(field_names, include_ocr_text))
            paths["csv"] = csv_path

        _write_json_file(
            paths["last_run"],
            {
                "status": "ready",
                "message": "采集目录已准备好。真正采集后会追加写入 records.csv。",
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "output_dir": output_dir,
                "paths": paths,
            },
        )

    return paths


def save_record(
    output_dir: str,
    file_prefix: str,
    save_mode: str,
    timestamp: float,
    model: str,
    source_label: str,
    ocr_text: str,
    fields: List[Dict[str, str]],
    include_ocr_text: bool = True,
    channel: str = "",
) -> Dict[str, str]:
    save_mode = (save_mode or "both").strip().lower()
    if save_mode not in ("txt", "csv", "both"):
        raise ValueError(f"不支持的保存方式：{save_mode}")
    output_dir = resolve_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    field_names = [item["name"] for item in fields]
    txt_path, csv_path = _get_output_paths(output_dir, file_prefix, field_names, timestamp)
    dt = datetime.fromtimestamp(timestamp)
    channel = _record_channel(model, channel)
    paths = {}

    with _WRITE_LOCK:
        if save_mode in ("txt", "both"):
            lines = [
                f"[{dt.strftime('%Y-%m-%d %H:%M:%S')}]",
                f"channel: {channel}",
                f"model: {model}",
                f"source: {source_label}",
            ]
            if include_ocr_text:
                lines.extend(["ocr_text:", ocr_text or ""])
            lines.append("fields:")
            for item in fields:
                lines.append(f"{item['name']}: {item['value']}")
            lines.append("")
            with open(txt_path, "a", encoding="utf-8") as file:
                file.write("\n".join(lines) + "\n")
            paths["txt"] = txt_path

        if save_mode in ("csv", "both"):
            headers = _build_record_headers(field_names, include_ocr_text)
            row = {}
            for item in fields:
                row[item["name"]] = _format_field_cell(item["name"], item["value"])

            archive_path = _ensure_csv_header(csv_path, headers)
            if archive_path:
                paths["archived_csv"] = archive_path
            with open(csv_path, "a", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=headers)
                writer.writerow(row)
            paths["csv"] = csv_path

    return paths


def save_detail_record(output_dir: str, payload: Dict) -> str:
    output_dir = resolve_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, DETAILS_JSONL_NAME)
    body = dict(payload or {})
    body.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    with _WRITE_LOCK:
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(body, ensure_ascii=False) + "\n")
    return path


def save_error_record(
    output_dir: str,
    file_prefix: str,
    timestamp: float,
    source_label: str,
    message: str,
    ocr_text: str = "",
) -> str:
    output_dir = resolve_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    dt = datetime.fromtimestamp(timestamp)
    path = os.path.join(output_dir, ERRORS_TXT_NAME)

    with _WRITE_LOCK:
        lines = [
            f"[{dt.strftime('%Y-%m-%d %H:%M:%S')}]",
            f"source: {source_label}",
            f"error: {message}",
        ]
        if ocr_text:
            lines.extend(["ocr_text:", ocr_text])
        lines.append("")
        with open(path, "a", encoding="utf-8") as file:
            file.write("\n".join(lines) + "\n")
    return path


def save_sample_record(
    output_dir: str,
    file_prefix: str,
    save_mode: str,
    fields_text: str,
    include_ocr_text: bool = True,
    channel: str = "测试",
    model: str = "测试写入",
) -> Dict[str, str]:
    timestamp = datetime.now().timestamp()
    sample_values = {
        "公司名称": "示例科技有限公司",
        "姓名/法人": "张三",
        "电话": "13800138000",
        "邮箱": "demo@example.com",
        "地址": "上海市徐汇区示例路 100 号",
    }
    fields = []
    for item in parse_fields_text(fields_text):
        fields.append(
            {
                "name": item["name"],
                "description": item["description"],
                "value": sample_values.get(item["name"], f"测试{item['name']}"),
            }
        )
    ocr_text = "\n".join([f"{item['name']}：{item['value']}" for item in fields])
    paths = save_record(
        output_dir,
        file_prefix,
        save_mode,
        timestamp,
        model,
        "sample",
        ocr_text,
        fields,
        include_ocr_text,
        channel,
    )
    paths["details"] = save_detail_record(
        output_dir,
        {
            "channel": channel,
            "model": model,
            "source": "sample",
            "ocr_text": ocr_text,
            "fields": fields,
        },
    )
    paths["last_run"] = write_last_run(
        output_dir,
        {
            "status": "sample_saved",
            "message": "测试样例已写入。真实采集会继续追加到 records.csv。",
            "paths": paths,
        },
    )
    return paths
