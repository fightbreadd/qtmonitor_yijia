import os
import sys


def resource_path(relative_path: str) -> str:
    """
    获取资源文件的绝对路径，兼容 PyInstaller 打包后的临时目录结构。
    用于访问打包在 exe 内部的只读资源（如 .qss、SSL 证书）。
    """
    if hasattr(sys, '_MEIPASS'):
        # PyInstaller 打包后，资源被解压到 sys._MEIPASS 临时目录
        base_path = sys._MEIPASS
    else:
        # 开发环境：以项目根目录（main.py 所在目录）为基准
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def app_dir() -> str:
    """
    获取应用程序所在目录（exe 所在目录或项目根目录）。
    用于存放用户可写的配置文件、日志等。
    """
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包后：exe 所在目录
        return os.path.dirname(sys.executable)
    else:
        # 开发环境：项目根目录
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
