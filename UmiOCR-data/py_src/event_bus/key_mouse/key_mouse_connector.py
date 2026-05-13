from PySide2.QtCore import QObject, Slot

from .keyboard import HotkeyCtrl


class KeyMouseConnector(QObject):
    @Slot(str, str, int, result=str)
    def addHotkey(self, keysName, title, press):
        return HotkeyCtrl.addHotkey(keysName, title, press)

    @Slot(str, str, int)
    def delHotkey(self, keysName, title, press):
        return HotkeyCtrl.delHotkey(keysName, title, press)

    @Slot(str, str, result=str)
    def addMouseButton(self, buttonName, title):
        return HotkeyCtrl.addMouseButton(buttonName, title)

    @Slot(str, str)
    def delMouseButton(self, buttonName, title):
        return HotkeyCtrl.delMouseButton(buttonName, title)

    @Slot(str, str, result=str)
    def readHotkey(self, runningTitle, finishTitle):
        return HotkeyCtrl.readHotkey(runningTitle, finishTitle)
