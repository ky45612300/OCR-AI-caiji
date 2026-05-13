# Umi-OCR 文档索引

本目录保存 Umi-OCR v2.1.5 及本地自定义功能的开发、调用和使用说明。

## 文档列表

1. [命令行手册](README_CLI.md)：软件控制、OCR、二维码、输出参数等命令行调用说明。
2. [HTTP 接口手册](http/README.md)：OCR、文档识别、二维码等 HTTP API 说明。
3. [字段采集说明](README_FieldCollector.md)：自定义“字段采集”页的配置、使用、输出和验证流程。

## 本地开发约定

1. 源码开发目录：`F:\DevTools\Umi-OCR-v2.1.5`。
2. 可运行验证目录：`F:\DevTools\Umi-OCR-v2.1.5-portable`。
3. 发布目录：`F:\Release\Umi-OCR-v2.1.5-custom-portable`。
4. 临时文件优先放在 `F:\CodexTemp`，避免占用 C 盘。
