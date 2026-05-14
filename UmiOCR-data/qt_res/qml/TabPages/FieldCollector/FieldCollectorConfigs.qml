import QtQuick 2.15
import "../../Configs"

Configs {
    property var tabPageRef: undefined
    property string defaultFields: "公司名称\n姓名/法人|联系人姓名或法定代表人\n电话\n邮箱\n地址"
    category_: "FieldCollector"

    function normalizePathForCompare(path) {
        return (path || "").trim().replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase()
    }

    function parentOutputDir(path) {
        let value = (path || "").trim().replace(/\\/g, "/").replace(/\/+$/, "")
        if(value.endsWith("/规则采集") || value.endsWith("/AI采集")) {
            value = value.substring(0, value.lastIndexOf("/"))
        }
        return value || "./field_collector_output"
    }

    function isDefaultRuleDir(path) {
        return normalizePathForCompare(path) === normalizePathForCompare("./field_collector_output/规则采集")
    }

    function isDefaultAiDir(path) {
        return normalizePathForCompare(path) === normalizePathForCompare("./field_collector_output/AI采集")
    }

    function splitSharedChannelDirs(saveNow) {
        if(saveNow === undefined)
            saveNow = true
        const ruleDir = getValue("collect.rulesOutputDir") || ""
        const aiDir = getValue("collect.aiOutputDir") || ""
        if(!ruleDir || !aiDir)
            return
        const ruleParent = parentOutputDir(ruleDir)
        const aiParent = parentOutputDir(aiDir)
        if(normalizePathForCompare(ruleParent) !== normalizePathForCompare(aiParent))
            return
        const parentDir = ruleParent
        setValue("collect.rulesOutputDir", parentDir + "/规则采集", true, saveNow)
        setValue("collect.aiOutputDir", parentDir + "/AI采集", true, saveNow)
    }

    function migrateOutputDirs() {
        const ruleDir = getValue("collect.rulesOutputDir") || ""
        const aiDir = getValue("collect.aiOutputDir") || ""
        let baseDir = getValue("collect.outputDir") || "./field_collector_output"
        if(ruleDir && !isDefaultRuleDir(ruleDir)) {
            baseDir = parentOutputDir(ruleDir)
        }
        else if(aiDir && !isDefaultAiDir(aiDir)) {
            baseDir = parentOutputDir(aiDir)
        }
        if(!ruleDir || isDefaultRuleDir(ruleDir)) {
            setValue("collect.rulesOutputDir", baseDir + "/规则采集", true, true)
        }
        if(!aiDir || isDefaultAiDir(aiDir)) {
            setValue("collect.aiOutputDir", baseDir + "/AI采集", true, true)
        }
        splitSharedChannelDirs(true)
        setValue("collect.outputDir", parentOutputDir(getValue("collect.rulesOutputDir")), false, true)
    }

    Component.onCompleted: {
        Qt.callLater(()=>{
            const fields = (getValue("collect.fields") || "").trim()
            if(fields === "" || fields === "姓名\n电话\n地址") {
                setValue("collect.fields", defaultFields, true, true)
            }
            if(!getValue("collect.switchMigrated")) {
                const oldMode = getValue("collect.extractMode") || "rules_first"
                if(oldMode === "llm_only") {
                    setValue("collect.enableRules", false, true, true)
                    setValue("collect.enableAI", true, true, true)
                }
                else if(oldMode === "rules_only") {
                    setValue("collect.enableRules", true, true, true)
                    setValue("collect.enableAI", false, true, true)
                }
                setValue("collect.switchMigrated", true, false, true)
            }
            migrateOutputDirs()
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
                "title": qsTr("采集规则"),
                "type": "textarea",
                "default": "",
                "rows": 5,
                "toolTip": qsTr("填写自然语言要求或标准规则。可点击“AI整理规则”让模型整理成规则采集和AI采集共用的规则。"),
            },
            "btns": {
                "title": qsTr("操作"),
                "btnsList": [
                    {
                        "text": qsTr("AI整理规则"),
                        "onClicked": ()=>{ tabPageRef && tabPageRef.refineRules() },
                        "textColorKey": "specialTextColor",
                    },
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
            "enableRules": {
                "title": qsTr("开启规则采集"),
                "default": true,
                "toolTip": qsTr("按本地规则提取公司名称、姓名/法人、电话、邮箱、地址，不调用大模型。"),
            },
            "enableAI": {
                "title": qsTr("开启AI采集"),
                "default": false,
                "toolTip": qsTr("调用上方大模型接口提取字段。可与规则采集同时开启，结果会分别保存。"),
            },
            "extractMode": {
                "type": "var",
                "default": "rules_first",
            },
            "switchMigrated": {
                "type": "var",
                "default": false,
            },
            "outputDir": {
                "type": "var",
                "default": "./field_collector_output",
                "save": false,
            },
            "rulesOutputDir": {
                "title": qsTr("规则采集目录"),
                "type": "file",
                "default": "./field_collector_output/规则采集",
                "selectExisting": true,
                "selectFolder": true,
                "dialogTitle": qsTr("选择规则采集目录"),
                "onChanged": ()=>{ Qt.callLater(()=>splitSharedChannelDirs(true)) },
            },
            "aiOutputDir": {
                "title": qsTr("AI采集目录"),
                "type": "file",
                "default": "./field_collector_output/AI采集",
                "selectExisting": true,
                "selectFolder": true,
                "dialogTitle": qsTr("选择AI采集目录"),
                "onChanged": ()=>{ Qt.callLater(()=>splitSharedChannelDirs(true)) },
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
        },
    }
}
