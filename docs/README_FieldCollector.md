# 字段采集说明

字段采集是基于 Umi-OCR v2.1.5 的自定义功能页，用于“图片 OCR/剪贴板文本 → 大模型抽取指定字段 → 保存 TXT/CSV 结果”的半自动信息录入流程。

## 功能入口

启动 Umi-OCR 后，在新标签页中打开“字段采集”。

页面支持四种来源：

1. 屏幕截图。
2. 粘贴剪贴板文本。
3. 粘贴剪贴板图片。
4. 拖入或选择本地图片路径。
5. 读取“截图OCR”页最近一次识别出的文本。

处理流程为：

```text
图片 -> OCR 识别 -> 本地规则/大模型 -> 字段结果 -> records.csv
文本 -> 本地规则/大模型 -> 字段结果 -> records.csv
截图OCR记录 -> 本地规则/大模型 -> 字段结果 -> records.csv
```

默认提取方式为“规则优先”：先用本地规则识别公司名称、姓名/法人、电话、邮箱、地址；规则没有命中且已配置大模型时，再调用大模型兜底。也可以在“提取方式”中改成“仅规则”或“仅大模型”。

“读取截图OCR”按钮会读取“截图OCR”页最近一次成功识别的文本，不会重复截图，也不会重复跑 OCR。

从当前版本开始，“截图OCR”页每次成功识别后也会自动按字段采集配置执行一次规则采集，并直接追加到 `records.csv`。也就是说，只要字段采集页里设置过输出目录和字段，后续在“截图OCR”页识别出的企业信息会自动落盘；“读取截图OCR”按钮只是手动兜底。

## 大模型接口要求

字段采集调用的是兼容 OpenAI API 风格的 HTTP 接口。

需要配置：

1. 接口地址：例如 `https://api.openai.com/v1`、`http://127.0.0.1:11434/v1`。
2. API Key：没有鉴权的本地服务可留空。
3. 模型名：可手动填写，也可先点击“拉取模型列表”，再在结果页点击模型按钮选择。
4. 超时时间：网络较慢或本地模型首次加载时可适当调大。
5. 附加提示词：用于补充字段格式、日期规范、缺省值规则等要求。

当前会访问以下接口：

```text
GET  /models
POST /chat/completions
```

全局设置里的 HTTP 服务端口用于外部程序调用 Umi-OCR，例如 `POST /api/ocr` 传入图片并获取 OCR 结果。字段采集页和截图OCR页位于同一个程序进程内，当前直接共享最近 OCR 文本，不需要绕 HTTP 端口。

模型返回内容应包含一个 JSON 对象。即使模型把 JSON 包在 Markdown 代码块中，程序也会尝试解析其中的 JSON 对象。

## 字段配置

“采集字段”一栏支持一行一个字段。当前自定义版默认字段为：

```text
公司名称
姓名/法人|联系人姓名或法定代表人
电话
邮箱
地址
```

也可以按需要改成类似下面的格式：

```text
姓名
电话
地址
日期|统一转成 YYYY-MM-DD
金额: 保留两位小数
```

字段名和说明之间可使用 `|`、`=`、`:`、`：` 分隔。重复字段名会被忽略。

## 输出文件

默认输出目录为：

```text
./field_collector_output
```

相对路径会以 `UmiOCR-data` 工作目录为基准解析。建议正式使用时改成明确的 F 盘目录，例如：

```text
F:\Release\Umi-OCR-field-output
```

保存方式支持：

1. TXT：便于人工查看。
2. CSV：便于 Excel 或表格软件继续处理。
3. TXT+CSV：同时保存两种格式。

当前版本借鉴固定采集文件方案，输出目录会使用固定文件名：

```text
records.csv     成功采集的表格结果，固定追加写入
records.txt     成功采集的人类可读文本结果
details.jsonl   每条记录的 OCR 原文、规则/AI 原始返回、调试细节
errors.txt      OCR 或大模型失败时的错误记录
last_run.json   最近一次准备、成功或失败的状态说明
```

`records.csv` 会保持工整表格，不再写入整段 OCR 原文。默认列为：

```text
采集时间,采集方式,公司名称,姓名/法人,电话,邮箱,地址,模型,来源
```

其中“采集方式”会明确标记 `规则`、`AI` 或 `测试`，便于后续排查是哪条链路产生了结果。电话字段会按 Excel 文本格式写入，避免被自动显示成科学计数法。

如果字段结构发生变化，旧的 `records.csv` 会自动归档为 `records_YYYYMMDD_HHMMSS.csv`，新的 `records.csv` 会重新写入表头，避免列错位。

如果 OCR 或大模型抽取失败，程序会在输出目录写入 `errors.txt`，并同步更新 `last_run.json`：

```text
errors.txt
last_run.json
```

这样即使没有生成正式 TXT/CSV，也能在输出目录看到失败原因和已识别到的 OCR 文本，方便继续排查。

## 已知限制

1. 字段采集依赖 OCR 文本质量；OCR 漏字或错字会影响模型抽取结果。
2. 当前尚未做批量文档的字段采集流程。
3. 当前文档为中文说明，多语言 `.ts/.qm` 翻译文件还需要后续用 `dev-tools/i18n/lupdate_all.py` 和 Weblate 流程补齐。
4. 隐藏窗口方式做启动冒烟测试时，`--quit` 曾未能结束测试进程；真实 GUI 手动测试时需要重点确认窗口启动、托盘、退出是否正常。

## 开发验证

字段采集工具层测试：

```powershell
F:\DevTools\Python312\python.exe -m unittest F:\DevTools\Umi-OCR-v2.1.5\dev-tools\tests\test_llm_field_collector.py
```

portable 自带 Python 运行测试：

```powershell
F:\DevTools\Umi-OCR-v2.1.5-portable\UmiOCR-data\runtime\python.exe F:\DevTools\Umi-OCR-v2.1.5\dev-tools\tests\test_llm_field_collector.py
```

编译检查：

```powershell
F:\DevTools\Umi-OCR-v2.1.5-portable\UmiOCR-data\runtime\python.exe -m compileall -q F:\DevTools\Umi-OCR-v2.1.5-portable\UmiOCR-data\py_src
```

建议的 GUI 端到端验收：

1. 打开 `F:\DevTools\Umi-OCR-v2.1.5-portable\Umi-OCR.exe`。
2. 打开“字段采集”页。
3. 填写本地或云端大模型接口。
4. 点击“拉取模型列表”，在结果页点击要使用的模型。
5. 点击“测试连通性”。
6. 可先点击“测试保存”，确认输出目录能生成 `records.csv`。
7. 在“截图OCR”页完成一次识别，回到“字段采集”页点击“读取截图OCR”。
8. 复制一段包含公司名称、姓名/法人、电话、邮箱、地址的文本，点击“粘贴采集”。
9. 再用一张包含这些字段的图片测试截图/粘贴/拖入。
10. 确认结果页显示 OCR/剪贴板文本、字段值、规则或模型原始返回和保存路径。
11. 确认 `records.csv`、`records.txt`、`errors.txt`、`last_run.json` 内容正常，中文没有乱码。
12. 关闭程序，确认进程和托盘都正常退出。
