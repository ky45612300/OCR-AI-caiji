import QtQuick 2.15
import "../Widgets"

Item {
    property string key: ""
    property var configs: undefined
    property var updateUI: ()=>{ console.log(`${key} 更新设置UI为 ${value()}`) }
    property int cursorShape_: Qt.ArrowCursor
    property string title: ""
    property var origin: undefined
    property bool advanced: false
    property bool titleTopAlign: false

    anchors.left: parent.left
    anchors.right: parent.right
    clip: true
    height: (advanced && !configs.advanced) ? 0 : (size_.line + size_.spacing)
    visible: !(advanced && !configs.advanced)

    Component.onCompleted: {
        origin = configs.originDict[key]
        title = origin.title
        updateUI()
        if(origin.toolTip) {
            toolTipLoader.sourceComponent = toolTip
        }
        if(origin.advanced) {
            advanced = origin.advanced
            title = "* " + title
        }
        Qt.callLater(() => {
            mouseAreaBackgroud.hoverEnabled = true
        })
    }

    function value(v = undefined) {
        if(v === undefined) {
            return configs.getValue(key)
        }
        configs.setValue(key, v)
    }

    Text_ {
        text: title
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: size_.smallSpacing
        anchors.rightMargin: size_.line
        anchors.verticalCenter: titleTopAlign ? undefined : parent.verticalCenter
        anchors.top: titleTopAlign ? parent.top : undefined
        anchors.topMargin: titleTopAlign ? size_.smallSpacing : 0
        clip: true
    }

    MouseAreaBackgroud {
        id: mouseAreaBackgroud
        cursorShape: cursorShape_
        hoverEnabled: false
    }

    Component {
        id: toolTip
        ToolTip_ {
            visible: mouseAreaBackgroud.hovered
            text: origin.toolTip
        }
    }

    Loader {
        id: toolTipLoader
    }
}
