import QtQuick 2.15
import "../../Configs"

Configs {
    property var tabPageRef: undefined
    property string defaultFields: "公司名称\n姓名/法人|联系人姓名或法定代表人\n电话\n邮箱\n地址"
    category_: "FieldCollector"

    Component.onCompleted: {
        Qt.callLater(()=>{
            const fields = (getValue("collect.fields") || "").trim()
            if(fields === "" || fields === "姓名\n电话\n地址") {
                setValue("collect.fields", defaultFields, true, true)
            }
        })
    }

    configDict: {
        "ocr": qmlapp.globalConfigs.ocrManager.deploy(this, "ocr"),

        "tbpu": {
            "title": qsTr("OCR文本后处理"),
            "type": "group",
            "parser": qmlapp.globalConfigs.utilsDicts.getTbpuParser(),
        },

        "llm": {
            "title": qsTr("大模型"),
            "type": "group",

            "baseUrl": {
                "title": qsTr("接口地址"),
                "default": "",
                "toolTip": qsTr("填写兼容 OpenAI 的接口前缀，例如 https://api.openai.com/v1 或 http://127.0.0.1:11434/v1"),
            },
            "apiKey": {
                "title": qsTr("API Key"),
                "default": "",
            },
            "model": {
                "title": qsTr("模型名"),
                "default": "",
                "toolTip": qsTr("可先拉取模型列表，再自动回填第一个模型"),
            },
            "timeoutSec": {
                "title": qsTr("超时时间"),
                "default": 30,
                "isInt": false,
                "min": 1,
                "max": 600,
                "unit": qsTr("秒"),
            },
            "temperature": {
                "title": qsTr("Temperature"),
                "default": 0,
                "isInt": false,
                "min": 0,
                "max": 2,
            },
            "systemPrompt": {
                "title": qsTr("附加提示词"),
                "type": "textarea",
                "default": "",
                "rows": 5,
                "toolTip": qsTr("可补充额外约束，例如字段格式、日期规范或输出偏好"),
            },
            "btns": {
                "title": qsTr("操作"),
                "btnsList": [
                    {
                        "text": qsTr("拉取模型列表"),
                        "onClicked": ()=>{ tabPageRef && tabPageRef.fetchModels() },
                        "textColorKey": "specialTextColor",
                    },
                    {
                        "text": qsTr("测试连通性"),
                        "onClicked": ()=>{ tabPageRef && tabPageRef.testConnection() },
                        "textColorKey": "yesColor",
                    },
                    {
                        "text": qsTr("测试保存"),
                        "onClicked": ()=>{ tabPageRef && tabPageRef.saveSample() },
                        "textColorKey": "specialTextColor",
                    },
                ],
            },
        },

        "collect": {
            "title": qsTr("字段采集"),
            "type": "group",

            "fields": {
                "title": qsTr("采集字段"),
                "type": "textarea",
                "default": defaultFields,
                "rows": 5,
                "toolTip": qsTr("一行一个字段。可写成 字段名|说明，例如：日期|统一转成YYYY-MM-DD"),
            },
            "extractMode": {
                "title": qsTr("提取方式"),
                "default": "rules_first",
                "optionsList": [
                    ["rules_first", qsTr("规则优先")],
                    ["rules_only", qsTr("仅规则")],
                    ["llm_only", qsTr("仅大模型")],
                ],
                "toolTip": qsTr("规则优先：先按公司/法人/电话/邮箱/地址等标签提取；规则没命中且已配置模型时，再调用大模型。"),
            },
            "outputDir": {
                "title": qsTr("输出目录"),
                "type": "file",
                "default": "./field_collector_output",
                "selectExisting": true,
                "selectFolder": true,
                "dialogTitle": qsTr("选择输出目录"),
            },
            "saveMode": {
                "title": qsTr("保存方式"),
                "default": "both",
                "optionsList": [
                    ["txt", qsTr("文本")],
                    ["csv", qsTr("表格(csv)")],
                    ["both", qsTr("文本+表格")],
                ],
            },
            "filePrefix": {
                "title": qsTr("兼容前缀"),
                "default": "field_collect",
                "toolTip": qsTr("旧版兼容参数；当前主要输出固定为 records.csv / records.txt / errors.txt。"),
            },
            "includeOcrText": {
                "title": qsTr("保存原始OCR文本"),
                "default": true,
            },
            "openDirBtns": {
                "title": qsTr("目录"),
                "btnsList": [
                    {
                        "text": qsTr("打开输出目录"),
                        "onClicked": ()=>{ tabPageRef && tabPageRef.openOutputDir() },
                        "textColorKey": "specialTextColor",
                    },
                ],
            },
        },
    }
}
