from time import time

from pynput import keyboard, mouse
from PySide2.QtCore import QMutex

from umi_log import logger
from ...platform import Platform
from ..pubsub_service import PubSubService


class _KeyTranslator:
    @staticmethod
    def key2name(key):
        return Platform.getKeyName(key)

    @staticmethod
    def names2set(keys_name):
        return set((keys_name or "").split("+"))

    @staticmethod
    def set2names(keys):
        keys = keys.copy()
        high_priority = ("win", "cmd", "shift", "ctrl", "alt")
        names = ""
        for name in high_priority:
            if name in keys:
                if names:
                    names += "+"
                names += name
                keys.discard(name)
        for name in keys:
            if names:
                names += "+"
            names += name
        return names


class _MouseTranslator:
    @staticmethod
    def button2name(button):
        if hasattr(button, "name"):
            return button.name
        return str(button).split(".")[-1]


class _HotkeyController:
    def __init__(self):
        self._listener = None
        self._mouseListener = None
        self._hotkeyList = [[], []]
        self._mouseButtonList = []
        self._hotkeyMutex = QMutex()
        self._mouseMutex = QMutex()
        self._status = 0
        self._pressSet = set()
        self._strict = True
        self._ttl = 30
        self._ttlDict = {}
        self._readRunningTitle = ""
        self._readFinishTitle = ""
        self.addHotkey("esc", "<<esc>>")

    def addHotkey(self, keysName, title, press=0):
        self._start()
        if press not in (0, 1):
            return f"[Error] press只能为0按下或1抬起，不能为 {press} 。"
        keySet = _KeyTranslator.names2set(keysName)
        self._hotkeyMutex.lock()
        try:
            hotkeys = self._hotkeyList[press]
            for item in hotkeys:
                if item["keySet"] == keySet:
                    msg = "[Success] 注册事件相同的重复快捷键。"
                    if item["title"] != title:
                        msg = (
                            f'[Warning] Registering same hotkey. The existing event for '
                            f'{keysName} is {item["title"]}, new event is {title} .'
                        )
                    return msg
            hotkeys.append({"keySet": keySet, "title": title})
            return "[Success]"
        finally:
            self._hotkeyMutex.unlock()

    def delHotkey(self, keysName="", title="", press=0):
        if press not in (0, 1):
            logger.error(f"press只能为0按下或1抬起，不能为 {press} 。")
            return
        keySet = _KeyTranslator.names2set(keysName)
        self._hotkeyMutex.lock()
        try:
            old_list = self._hotkeyList[press]
            new_list = []
            for item in old_list:
                if (keysName and item["keySet"] == keySet) or (
                    title and title == item["title"]
                ):
                    continue
                new_list.append(item)
            self._hotkeyList[press] = new_list
        finally:
            self._hotkeyMutex.unlock()

    def addMouseButton(self, buttonName, title):
        self._start()
        buttonName = (buttonName or "").strip().lower()
        if not buttonName:
            return "[Error] buttonName cannot be empty."
        self._mouseMutex.lock()
        try:
            for item in self._mouseButtonList:
                if item["button"] == buttonName:
                    msg = "[Success] Registering same mouse button."
                    if item["title"] != title:
                        msg = (
                            f'[Warning] Registering same mouse button. The existing event for '
                            f'{buttonName} is {item["title"]}, new event is {title} .'
                        )
                    return msg
            self._mouseButtonList.append({"button": buttonName, "title": title})
            return "[Success]"
        finally:
            self._mouseMutex.unlock()

    def delMouseButton(self, buttonName="", title=""):
        buttonName = (buttonName or "").strip().lower()
        self._mouseMutex.lock()
        try:
            new_list = []
            for item in self._mouseButtonList:
                if (buttonName and item["button"] == buttonName) or (
                    title and item["title"] == title
                ):
                    continue
                new_list.append(item)
            self._mouseButtonList = new_list
        finally:
            self._mouseMutex.unlock()

    def readHotkey(
        self, runningTitle="<<readHotkeyRunning>>", finishTitle="<<readHotkeyFinish>>"
    ):
        self._start()
        if self._status == 1:
            return "[Warning] Recording is running. 当前快捷键录制已在进行，不能同时录制！"
        self._status = 1
        self._readRunningTitle = runningTitle
        self._readFinishTitle = finishTitle
        return "[Success]"

    def _start(self):
        if not self._listener:
            self._listener = keyboard.Listener(
                on_press=self._onPress, on_release=self._onRelease
            )
            self._listener.start()
        if not self._mouseListener:
            self._mouseListener = mouse.Listener(on_click=self._onMouseClick)
            self._mouseListener.start()

    def _onPress(self, key):
        keyName = _KeyTranslator.key2name(key)
        if keyName in self._pressSet:
            return
        self._checkTTL()
        self._pressSet.add(keyName)
        self._ttlDict[keyName] = time() + self._ttl
        if self._status == 0:
            self._checkKeyEvent(0, keyName)
        elif self._status == 1:
            self._readRunning()

    def _onRelease(self, key):
        keyName = _KeyTranslator.key2name(key)
        if keyName not in self._pressSet:
            return
        self._checkTTL()
        if self._status == 0:
            self._checkKeyEvent(1, keyName)
        elif self._status == 1:
            self._readFinish()
        if keyName in self._pressSet:
            self._pressSet.discard(keyName)
            self._ttlDict.pop(keyName, None)

    def _onMouseClick(self, x, y, button, pressed):
        if not pressed or self._status != 0:
            return
        buttonName = _MouseTranslator.button2name(button)
        self._checkMouseEvent(buttonName)

    def _checkKeyEvent(self, press, nowKey):
        hotkeys = self._hotkeyList[press]
        if self._strict:
            for item in hotkeys:
                if item["keySet"] == self._pressSet:
                    PubSubService.publish(item["title"])
        else:
            for item in hotkeys:
                if item["keySet"] <= self._pressSet and nowKey in item["keySet"]:
                    PubSubService.publish(item["title"])

    def _checkMouseEvent(self, buttonName):
        self._mouseMutex.lock()
        try:
            button_list = self._mouseButtonList[:]
        finally:
            self._mouseMutex.unlock()
        for item in button_list:
            if item["button"] == buttonName:
                PubSubService.publish(item["title"])

    def _readRunning(self):
        names = _KeyTranslator.set2names(self._pressSet)
        PubSubService.publish(self._readRunningTitle, names)

    def _readFinish(self):
        self._status = 0
        if "esc" in self._pressSet:
            PubSubService.publish(self._readFinishTitle, "")
        else:
            names = _KeyTranslator.set2names(self._pressSet)
            PubSubService.publish(self._readFinishTitle, names)

    def _checkTTL(self):
        nowTime = time()
        for keyName in self._pressSet.copy():
            if nowTime >= self._ttlDict[keyName]:
                logger.debug(f"忽略超时按键 {keyName}")
                self._ttlDict.pop(keyName, None)
                self._pressSet.discard(keyName)


HotkeyCtrl = _HotkeyController()
