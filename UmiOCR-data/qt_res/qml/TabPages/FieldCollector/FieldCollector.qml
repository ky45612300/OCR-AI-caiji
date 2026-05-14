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
    property string latestChannel: ""
    property string latestModel: ""
    property string currentModel: ""
    property string currentOutputDir: ""

    function fetchModels() {
        serviceBusy = true
        refreshOutputDir()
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

    function refineRules() {
        serviceBusy = true
        statusText = qsTr("正在让AI整理采集规则...")
        const res = callPy("refineRules", configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            serviceBusy = false
            qmlapp.popup.message(qsTr("整理采集规则失败"), res, "error")
        }
    }

    function saveSample() {
        refreshOutputDir()
        statusText = qsTr("正在写入测试样例...")
        const res = callPy("saveSample", configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            collecting = false
            qmlapp.popup.message(qsTr("写入测试样例失败"), res, "error")
        }
    }

    function collectLatestScreenshotOcr() {
        refreshOutputDir()
        imageText.showTextBoxes([])
        latestOcrText = ""
        latestRawContent = ""
        latestSavedPathsText = ""
        latestFields = []
        latestChannel = ""
        latestModel = ""
        statusText = qsTr("正在读取截图OCR最近结果...")
        const res = callPy("collectLatestScreenshotOcr", configsComp.getValueDict())
        if(!res.startsWith("[Success]")) {
            collecting = false
            qmlapp.popup.message(qsTr("读取截图OCR失败"), res, "error")
        }
    }

    function openOutputDir() {
        const path = refreshOutputDir().split("\n")[0].replace(/^.*?:\s*/, "")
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
        latestChannel = ""
        latestModel = ""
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
            imageText.showTextBoxes([])
            latestOcrText = res.text
            latestRawContent = ""
            latestSavedPathsText = ""
            latestFields = []
            latestChannel = ""
            latestModel = ""
            statusText = qsTr("正在采集剪贴板文本...")
            const collectRes = callPy("collectText", res.text, configsComp.getValueDict())
            if(!collectRes.startsWith("[Success]")) {
                collecting = false
                qmlapp.popup.message(qsTr("启动文本采集失败"), collectRes, "error")
            }
            return
        }
        qmlapp.popup.simple(qsTr("剪贴板中没有可采集内容"), qsTr("请复制企业信息文本，或复制/拖入图片后再试。"))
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
        latestChannel = ""
        latestModel = ""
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

    function currentModelIndex() {
        for(let i=0; i<latestModels.length; i++) {
            if(latestModels[i] === currentModel)
                return i
        }
        return latestModels.length > 0 ? 0 : -1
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
            qsTr("%1 请点击模型卡片或下拉框选择模型，然后截图、粘贴文本/图片或拖入图片开始采集。").arg(payload.message) :
            payload.message
        if(payload.ok) {
            tabPanel.currentIndex = 1
            const extra = latestModels.length > 0 ?
                qsTr("\n可以直接点击模型卡片；点“返回设置”可回到参数页。") : ""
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

    function onRulesRefined(payload) {
        serviceBusy = false
        statusText = payload.message
        if(payload.ok) {
            configsComp.setValue("llm.systemPrompt", payload.rules || "", true, true)
            latestRawContent = payload.rawContent || ""
            qmlapp.popup.simple(qsTr("采集规则已整理"), payload.message)
        }
        else {
            qmlapp.popup.message(qsTr("整理采集规则失败"), payload.message, "error")
        }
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
        latestChannel = payload.channel || ""
        latestModel = payload.model || ""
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
                toolTip: qsTr("粘贴文本或图片采集")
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
                                toolTip: qsTr("粘贴文本或图片采集"),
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
                    tips: qsTr("截图、拖入图片，或粘贴文本/图片")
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
                                    visible: latestChannel !== ""
                                    text: qsTr("最近通道：%1　模型/规则：%2").arg(latestChannel).arg(latestModel || qsTr("未记录"))
                                    color: theme.specialTextColor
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
                                Row {
                                    width: statusColumn.width
                                    height: size_.line * 1.3
                                    spacing: size_.smallSpacing

                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("返回设置")
                                        bgColor_: theme.bgColor
                                        textColor_: theme.textColor
                                        onClicked: tabPanel.currentIndex = 0
                                    }
                                    Button_ {
                                        width: size_.line * 5.2
                                        height: parent.height
                                        text_: qsTr("测试保存")
                                        bgColor_: theme.bgColor
                                        textColor_: theme.yesColor
                                        onClicked: collectorPage.saveSample()
                                    }
                                    Button_ {
                                        width: size_.line * 5.4
                                        height: parent.height
                                        text_: qsTr("读取截图OCR")
                                        bgColor_: theme.bgColor
                                        textColor_: theme.specialTextColor
                                        onClicked: collectorPage.collectLatestScreenshotOcr()
                                    }
                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("打开目录")
                                        bgColor_: theme.bgColor
                                        textColor_: theme.specialTextColor
                                        onClicked: collectorPage.openOutputDir()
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
                            height: modelColumn.height + size_.spacing * 2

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
                                    text: latestModels.length > 0 ?
                                        qsTr("可点击模型卡片选择模型；如果只开启规则采集，也可以直接读取截图OCR或粘贴文本采集。") :
                                        qsTr("规则采集不需要模型；如需AI采集，请先在设置页填写接口地址并拉取模型列表。")
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                ComboBox {
                                    id: modelComboBox
                                    width: modelColumn.width
                                    height: size_.line * 1.35
                                    enabled: latestModels.length > 0
                                    model: latestModels
                                    currentIndex: currentModelIndex()
                                    onActivated: {
                                        if(index >= 0 && index < latestModels.length)
                                            collectorPage.selectModel(latestModels[index])
                                    }

                                    contentItem: Text {
                                        text: modelComboBox.displayText || qsTr("未选择模型")
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.leftMargin: size_.smallSpacing
                                        anchors.rightMargin: size_.smallSpacing
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: size_.text
                                        font.family: theme.fontFamily
                                        color: theme.textColor
                                        elide: Text.ElideMiddle
                                    }
                                    background: Rectangle {
                                        color: theme.coverColor1
                                        border.width: 1
                                        border.color: modelComboBox.enabled ? theme.specialTextColor : theme.coverColor2
                                        radius: size_.btnRadius
                                    }
                                    delegate: ItemDelegate {
                                        width: modelComboBox.width
                                        height: size_.line * 1.35
                                        highlighted: modelComboBox.highlightedIndex === index
                                        background: Rectangle {
                                            color: highlighted ? theme.coverColor3 : theme.bgColor
                                        }
                                        contentItem: Text {
                                            text: modelData
                                            font.pixelSize: size_.text
                                            font.family: theme.fontFamily
                                            color: modelData === selectedModel() ? theme.specialTextColor : theme.textColor
                                            font.bold: modelData === selectedModel()
                                            verticalAlignment: Text.AlignVCenter
                                            elide: Text.ElideMiddle
                                        }
                                    }
                                }
                                Text_ {
                                    text: qsTr("当前模型：%1").arg(selectedModel() || qsTr("未选择"))
                                    color: selectedModel() ? theme.specialTextColor : theme.noColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                Row {
                                    width: modelColumn.width
                                    height: size_.line * 1.3
                                    spacing: size_.smallSpacing

                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("返回设置")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.textColor
                                        onClicked: tabPanel.currentIndex = 0
                                    }
                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("截图采集")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.specialTextColor
                                        onClicked: collectorPage.screenshot()
                                    }
                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("粘贴采集")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.specialTextColor
                                        onClicked: collectorPage.paste()
                                    }
                                    Button_ {
                                        width: size_.line * 5.4
                                        height: parent.height
                                        text_: qsTr("读取截图OCR")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.specialTextColor
                                        onClicked: collectorPage.collectLatestScreenshotOcr()
                                    }
                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("测试保存")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.yesColor
                                        onClicked: collectorPage.saveSample()
                                    }
                                    Button_ {
                                        width: size_.line * 4.5
                                        height: parent.height
                                        text_: qsTr("打开目录")
                                        bgColor_: theme.coverColor1
                                        textColor_: theme.textColor
                                        onClicked: collectorPage.openOutputDir()
                                    }
                                }
                                Text_ {
                                    text: qsTr("输出目录：%1").arg(currentOutputDir || qsTr("未解析"))
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                                Text_ {
                                    visible: latestModels.length > 0
                                    text: qsTr("模型列表已整理为常用模型优先；如果下拉框里没有想要的模型，也可以返回设置页手动填写模型名。")
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
                            }
                        }

                        Rectangle {
                            width: parent.width
                            color: theme.bgColor
                            border.width: 1
                            border.color: theme.coverColor2
                            radius: size_.btnRadius
                            height: latestModels.length > 0 ? recentModelColumn.height + size_.spacing * 2 : 0
                            visible: latestModels.length > 0

                            Column {
                                id: recentModelColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: size_.spacing
                                spacing: size_.smallSpacing

                                Text_ {
                                    text: qsTr("点击选择模型")
                                    color: theme.textColor
                                }
                                Repeater {
                                    model: Math.min(latestModels.length, 12)
                                    Rectangle {
                                        property string modelName: latestModels[index]
                                        width: recentModelColumn.width
                                        height: size_.line * 1.25
                                        color: modelName === selectedModel() ? theme.coverColor3 : theme.coverColor1
                                        border.width: 1
                                        border.color: modelName === selectedModel() ? theme.specialTextColor : theme.coverColor2
                                        radius: size_.btnRadius

                                        Text_ {
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.bottom: parent.bottom
                                            anchors.leftMargin: size_.smallSpacing
                                            anchors.rightMargin: size_.smallSpacing
                                            text: modelName === selectedModel() ? qsTr("已选：%1").arg(modelName) : modelName
                                            color: modelName === selectedModel() ? theme.specialTextColor : theme.textColor
                                            font.bold: modelName === selectedModel()
                                            elide: Text.ElideMiddle
                                            verticalAlignment: Text.AlignVCenter
                                            clip: true
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: collectorPage.selectModel(modelName)
                                        }
                                    }
                                }
                                Text_ {
                                    visible: latestModels.length > 12
                                    text: qsTr("还有 %1 个模型，请在上方下拉框中查看。").arg(latestModels.length - 12)
                                    color: theme.subTextColor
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
                                        height: nameText.implicitHeight + valueText.implicitHeight + size_.smallSpacing * 3

                                        Text_ {
                                            id: nameText
                                            anchors.left: parent.left
                                            anchors.top: parent.top
                                            anchors.leftMargin: size_.smallSpacing
                                            anchors.topMargin: size_.smallSpacing
                                            anchors.right: parent.right
                                            anchors.rightMargin: size_.smallSpacing
                                            text: latestFields[index].name
                                            color: theme.specialTextColor
                                            wrapMode: Text.WrapAnywhere
                                        }
                                        Text_ {
                                            id: valueText
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: nameText.bottom
                                            anchors.leftMargin: size_.smallSpacing
                                            anchors.rightMargin: size_.smallSpacing
                                            text: latestFields[index].value || ""
                                            color: theme.textColor
                                            wrapMode: Text.WrapAnywhere
                                        }
                                    }
                                }
                                Text_ {
                                    visible: latestFields.length === 0
                                    text: qsTr("暂无采集结果。可先在“截图OCR”页识别，再点“读取截图OCR”；也可粘贴文本/图片或点“测试保存”确认目录可写。")
                                    color: theme.subTextColor
                                    wrapMode: Text.WrapAnywhere
                                }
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
                            text: qsTr("规则/AI详情")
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
