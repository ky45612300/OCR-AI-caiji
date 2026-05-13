import QtQuick 2.15
import QtQuick.Controls 2.15

import ".."
import "../../Widgets"
import "../../Widgets/ImageViewer"

TabPage {
    id: collectorPage
    configsComp: FieldCollectorConfigs {
        id: configsComp
        tabPageRef: collectorPage
    }

    property bool collecting: false
    property bool serviceBusy: false
    property string statusText: qsTr("等待截图、粘贴或拖入图片")
    property string latestOcrText: ""
    property string latestRawContent: ""
    property string latestSavedPathsText: ""
    property var latestFields: []
    property var latestModels: []
    property string currentModel: ""
    property string currentOutputDir: ""

    function fetchModels() {
        serviceBusy = true
        statusText = qsTr("正在拉取模型列表...")
        const res = callPy("fetchModels", configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            serviceBusy = false
            qmlapp.popup.message(qsTr("拉取模型列表失败"), res, "error")
        }
    }

    function testConnection() {
        serviceBusy = true
        statusText = qsTr("正在测试连通性...")
        const res = callPy("testConnection", configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            serviceBusy = false
            qmlapp.popup.message(qsTr("测试连通性失败"), res, "error")
        }
    }

    function openOutputDir() {
        const path = refreshOutputDir()
        if(path) {
            qmlapp.utilsConnector.startfile(path)
        }
    }

    function refreshOutputDir() {
        currentOutputDir = callPy("resolveOutputDir", configsComp.getValueDict()) || ""
        return currentOutputDir
    }

    function screenshot() {
        refreshOutputDir()
        qmlapp.imageManager.screenshot(screenshotEnd)
    }

    function screenshotEnd(clipID) {
        if(!clipID)
            return
        if(clipID.startsWith && clipID.startsWith("[")) {
            qmlapp.popup.message(qsTr("截图失败"), clipID, "error")
            return
        }
        imageText.showImgID(clipID)
        imageText.showTextBoxes([])
        latestOcrText = ""
        latestRawContent = ""
        latestSavedPathsText = ""
        latestFields = []
        const res = callPy("collectImgID", clipID, configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            collecting = false
            qmlapp.popup.message(qsTr("启动采集失败"), res, "error")
        }
    }

    function paste() {
        refreshOutputDir()
        const res = qmlapp.imageManager.getPaste()
        if(res.error) {
            qmlapp.popup.message(qsTr("获取剪贴板失败"), res.error, "error")
            return
        }
        if(res.imgID) {
            screenshotEnd(res.imgID)
            return
        }
        if(res.paths) {
            ocrPaths(res.paths)
            return
        }
        if(res.text) {
            qmlapp.popup.simple(qsTr("剪贴板中是文本"), res.text)
            return
        }
        qmlapp.popup.simple(qsTr("剪贴板中没有可识别图片"), "")
    }

    function ocrPaths(paths) {
        refreshOutputDir()
        qmlapp.asynFilesLoader.run(paths, "image", false, onAddImages)
    }

    function onAddImages(paths) {
        if(!paths || paths.length < 1) {
            qmlapp.popup.simple(qsTr("没有可用图片"), "")
            return
        }
        imageText.showPath(paths[0])
        imageText.showTextBoxes([])
        latestOcrText = ""
        latestRawContent = ""
        latestSavedPathsText = ""
        latestFields = []
        const res = callPy("collectPaths", paths, configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            collecting = false
            qmlapp.popup.message(qsTr("启动采集失败"), res, "error")
        }
    }

    function applyModelList(models) {
        latestModels = models || []
        refreshCurrentModel()
        if(currentModel === "" && latestModels.length > 0) {
            selectModel(latestModels[0], false)
        }
    }

    function refreshCurrentModel() {
        currentModel = configsComp.getValue("llm.model") || ""
    }

    function selectedModel() {
        return currentModel
    }

    function selectModel(model, showMessage=true) {
        if(!model)
            return
        currentModel = model
        configsComp.setValue("llm.model", model, true, true)
        statusText = qsTr("已选择模型：%1").arg(model)
        if(showMessage)
            qmlapp.popup.simple(qsTr("已选择模型"), model)
    }

    function onModelsFetched(payload) {
        serviceBusy = false
        applyModelList(payload.models)
        statusText = payload.ok ?
            qsTr("%1 请选择模型，然后截图、粘贴或拖入图片开始采集。").arg(payload.message) :
            payload.message
        if(payload.ok) {
            tabPanel.currentIndex = 1
            const extra = latestModels.length > 0 ?
                qsTr("\n请在结果页的模型列表中点击要使用的模型。") : ""
            qmlapp.popup.simple(qsTr("模型列表拉取完成"), payload.message + extra)
        }
        else {
            qmlapp.popup.message(qsTr("模型列表拉取失败"), payload.message, "error")
        }
    }

    function onConnectionTested(payload) {
        serviceBusy = false
        applyModelList(payload.models)
        statusText = payload.message
        if(payload.ok)
            qmlapp.popup.simple(qsTr("连通性测试成功"), payload.message)
        else
            qmlapp.popup.message(qsTr("连通性测试失败"), payload.message, "error")
    }

    function onCollectBatchStart(total) {
        refreshCurrentModel()
        refreshOutputDir()
        collecting = true
        statusText = qsTr("正在采集，共 %1 项...").arg(total)
        tabPanel.currentIndex = 1
    }

    function onCollectResult(payload) {
        if(payload.source) {
            if(payload.source.imgID)
                imageText.showImgID(payload.source.imgID)
            else if(payload.source.imgPath)
                imageText.showPath(payload.source.imgPath)
        }
        if(payload.ocr && payload.ocr.raw && payload.ocr.raw.code === 100) {
            imageText.showTextBoxes(payload.ocr.raw)
            latestOcrText = payload.ocr.text || ""
        }
        else {
            imageText.showTextBoxes([])
            latestOcrText = payload.ocr ? payload.ocr.text || "" : ""
        }
        latestFields = payload.fields || []
        latestRawContent = payload.rawContent || ""
        currentOutputDir = payload.outputDir || currentOutputDir
        const pathTexts = []
        if(payload.savedPaths) {
            for(let key in payload.savedPaths) {
                pathTexts.push(`${key}: ${payload.savedPaths[key]}`)
            }
        }
        latestSavedPathsText = pathTexts.join("\n")
        statusText = payload.message || statusText
        tabPanel.currentIndex = 1
        if(payload.ok) {
            qmlapp.popup.simple(
                qsTr("采集完成 %1/%2").arg(payload.index).arg(payload.total),
                statusText
            )
        }
        else {
            qmlapp.popup.message(
                qsTr("采集失败 %1/%2").arg(payload.index).arg(payload.total),
                statusText,
                "error"
            )
        }
    }

    function onCollectBatchEnd(summary) {
        collecting = false
        statusText = summary.ok ?
            qsTr("采集完成：%1/%2 成功").arg(summary.successCount).arg(summary.total) :
            qsTr("采集结束：%1/%2 成功").arg(summary.successCount).arg(summary.total)
    }

    Item {
        id: leftCtrlPanel
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        visible: doubleLayout.isRow && doubleLayout.hideAB === 1
        anchors.leftMargin: visible ? size_.smallSpacing : 0
        width: visible ? size_.line * 1.5 : 0

        Column {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.rightMargin: -size_.smallSpacing
            spacing: size_.spacing

            Item {
                anchors.left: parent.left
                anchors.right: parent.right
                height: width
            }

            IconButton {
                anchors.left: parent.left
                anchors.right: parent.right
                height: width
                icon_: "screenshot"
                color: theme.textColor
                toolTip: qsTr("屏幕截图")
                onClicked: collectorPage.screenshot()
            }
            IconButton {
                anchors.left: parent.left
                anchors.right: parent.right
                height: width
                icon_: "paste"
                color: theme.textColor
                toolTip: qsTr("粘贴图片")
                onClicked: collectorPage.paste()
            }
        }
    }

    DoubleSwitchableLayout {
        id: doubleLayout
        saveKey: "FieldCollector_1"
        anchors.left: leftCtrlPanel.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.right: parent.right

        itemA: Panel {
            anchors.fill: parent
            clip: true

            Item {
                id: leftTop
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: size_.spacing
                anchors.bottomMargin: 0
                height: size_.line * 1.5

                Row {
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    spacing: size_.smallSpacing

                    IconButtonBar {
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        btnList: [
                            {
                                icon: "screenshot",
                                onClicked: collectorPage.screenshot,
                                color: theme.textColor,
                                bgColor: theme.bgColor,
                                text: qsTr("截图"),
                                toolTip: qsTr("屏幕截图"),
                            },
                            {
                                icon: "paste",
                                onClicked: collectorPage.paste,
                                color: theme.textColor,
                                bgColor: theme.bgColor,
                                text: qsTr("粘贴"),
                                toolTip: qsTr("粘贴图片"),
                            },
                        ]
                    }
                }

                Text_ {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    width: parent.width * 0.45
                    horizontalAlignment: Text.AlignRight
                    verticalAlignment: Text.AlignVCenter
                    text: statusText
                    color: theme.subTextColor
                    clip: true
                }
            }

            ImageWithText {
                id: imageText
                anchors.top: leftTop.bottom
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: size_.spacing
                anchors.topMargin: size_.smallSpacing

                Loading {
                    visible: collecting || serviceBusy
                    anchors.centerIn: parent
                }

                DefaultTips {
                    visibleFlag: (collecting || serviceBusy) ? "run" : "none"
                    anchors.fill: parent
                    tips: qsTr("截图、拖入或粘贴图片")
                }
            }
        }

        itemB: Panel {
            anchors.fill: parent

            TabPanel {
                id: tabPanel
                anchors.fill: parent
                anchors.margins: size_.spacing
                isMenuTop: doubleLayout.isRow
                menuHeight: size_.line * 1.5

                ScrollView {
                    id: resultView
                    visible: false
                    anchors.fill: parent
                    contentWidth: width
                    clip: true

                    Column {
                        width: resultView.width - size_.smallSpacing
                        spacing: size_.spacing

                        Rectangle {
                            width: parent.width
                            color: theme.coverColor1
                            radius: size_.btnRadius
                            height: statusColumn.height + size_.spacing * 2

                            Column {
                                id: statusColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: size_.spacing
                                spacing: size_.smallSpacing

                                Text_ {
                                    text: qsTr("当前状态")
                                    color: theme.textColor
                                }
                                Text_ {
                                    text: statusText
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                Text_ {
                                    visible: currentOutputDir !== ""
                                    text: qsTr("输出目录：%1").arg(currentOutputDir)
                                    color: theme.specialTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                Text_ {
                                    visible: latestSavedPathsText !== ""
                                    text: latestSavedPathsText
                                    color: theme.specialTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                            }
                        }

                        Rectangle {
                            visible: latestModels.length > 0
                            width: parent.width
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius
                            height: visible ? modelColumn.height + size_.spacing * 2 : 0

                            Column {
                                id: modelColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: size_.spacing
                                spacing: size_.smallSpacing

                                Text_ {
                                    text: qsTr("选择模型")
                                    color: theme.textColor
                                }
                                Text_ {
                                    text: qsTr("当前模型：%1").arg(selectedModel() || qsTr("未选择"))
                                    color: selectedModel() ? theme.specialTextColor : theme.noColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                Column {
                                    id: modelListColumn
                                    width: modelColumn.width
                                    height: childrenRect.height
                                    spacing: size_.smallSpacing

                                    Repeater {
                                        model: latestModels.length

                                        Rectangle {
                                            width: modelListColumn.width
                                            height: size_.line * 1.25
                                            radius: size_.btnRadius
                                            color: selectedModel() === latestModels[index] ?
                                                theme.specialTextColor : theme.coverColor1
                                            border.width: selectedModel() === latestModels[index] ? 0 : 1
                                            border.color: theme.coverColor2

                                            Text_ {
                                                anchors.fill: parent
                                                anchors.leftMargin: size_.smallSpacing
                                                anchors.rightMargin: size_.smallSpacing
                                                text: latestModels[index]
                                                color: selectedModel() === latestModels[index] ?
                                                    theme.bgColor : theme.textColor
                                                font.bold: selectedModel() === latestModels[index]
                                                verticalAlignment: Text.AlignVCenter
                                                clip: true
                                                elide: Text.ElideMiddle
                                            }
                                            MouseAreaBackgroud {
                                                radius_: parent.radius
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: collectorPage.selectModel(latestModels[index])
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Rectangle {
                            width: parent.width
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius
                            height: fieldColumn.height + size_.spacing * 2

                            Column {
                                id: fieldColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: size_.spacing
                                spacing: size_.smallSpacing

                                Text_ {
                                    text: qsTr("采集字段")
                                    color: theme.textColor
                                }
                                Repeater {
                                    model: latestFields.length
                                    Rectangle {
                                        width: fieldColumn.width
                                        color: theme.coverColor1
                                        radius: size_.btnRadius
                                        height: Math.max(nameText.implicitHeight, valueText.implicitHeight) + size_.smallSpacing * 2

                                        Text_ {
                                            id: nameText
                                            anchors.left: parent.left
                                            anchors.top: parent.top
                                            anchors.bottom: parent.bottom
                                            anchors.leftMargin: size_.smallSpacing
                                            width: parent.width * 0.28
                                            text: latestFields[index].name
                                            color: theme.specialTextColor
                                            wrapMode: Text.WrapAnywhere
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        Text_ {
                                            id: valueText
                                            anchors.left: nameText.right
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.bottom: parent.bottom
                                            anchors.leftMargin: size_.smallSpacing
                                            anchors.rightMargin: size_.smallSpacing
                                            text: latestFields[index].value || ""
                                            color: theme.textColor
                                            wrapMode: Text.WrapAnywhere
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                    }
                                }
                                Text_ {
                                    visible: latestFields.length === 0
                                    text: qsTr("暂无采集结果。请先选择模型，然后在左侧截图、粘贴或拖入图片；仅设置采集字段不会生成文件。")
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                            }
                        }

                        Text_ {
                            text: qsTr("最近拉取的模型列表")
                            color: theme.textColor
                        }
                        Rectangle {
                            width: parent.width
                            height: size_.line * 4
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius

                            TextEdit_ {
                                anchors.fill: parent
                                anchors.margins: size_.smallSpacing
                                readOnly: true
                                text: latestModels.length > 0 ? latestModels.join("\n") : qsTr("暂无")
                            }
                        }

                        Text_ {
                            text: qsTr("OCR文本")
                            color: theme.textColor
                        }
                        Rectangle {
                            width: parent.width
                            height: size_.line * 5
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius

                            TextEdit_ {
                                anchors.fill: parent
                                anchors.margins: size_.smallSpacing
                                readOnly: true
                                text: latestOcrText
                            }
                        }

                        Text_ {
                            text: qsTr("模型原始返回")
                            color: theme.textColor
                        }
                        Rectangle {
                            width: parent.width
                            height: size_.line * 5
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius

                            TextEdit_ {
                                anchors.fill: parent
                                anchors.margins: size_.smallSpacing
                                readOnly: true
                                text: latestRawContent
                            }
                        }
                    }
                }

                tabsModel: [
                    {
                        "key": "configs",
                        "title": qsTr("设置"),
                        "component": configsComp.panelComponent,
                    },
                    {
                        "key": "result",
                        "title": qsTr("结果"),
                        "component": resultView,
                    },
                ]
            }
        }
    }

    DropArea_ {
        anchors.fill: parent
        callback: collectorPage.ocrPaths
    }
}
