from PySide2.QtCore import QObject

from umi_log import logger


class Page(QObject):
    def __init__(self, ctrlKey, controller):
        super().__init__()
        self.ctrlKey = ctrlKey
        self.controller = controller
        logger.debug(f"py控制器 {self.ctrlKey} 实例化！")

    def __del__(self):
        logger.debug(f"py控制器 {self.ctrlKey} 销毁！")

    def callQml(self, funcName, *args):
        return self.controller.callQml(self.ctrlKey, funcName, *args)

    def callQmlInMain(self, funcName, *args):
        self.callFunc(self.callQml, funcName, *args)

    def callFunc(self, func, *args):
        return self.controller.callFunc(func, *args)

    def getQmlValueDict(self):
        return self.controller.callQml(self.ctrlKey, "getValueDict").toVariant()

    def getQmlOriginDict(self):
        return self.controller.callQml(self.ctrlKey, "getOriginDict").toVariant()

    def setQmlValue(self, key, val):
        return self.controller.callQml(self.ctrlKey, "setValue", key, val)
