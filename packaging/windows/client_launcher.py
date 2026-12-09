"""Ponto de entrada do Cliente VMS distribuído para Windows."""
import asyncio
import os
import sys
from argparse import Namespace

from livekit import rtc
from PySide6.QtWidgets import QApplication

from vms.desktop import ClientWindow, main


def check_installation():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    args = Namespace(url="ws://127.0.0.1:7880", token="", viewer_token="")
    window = ClientWindow(args)
    if window.tabs.count() != 2:
        raise RuntimeError("A janela do cliente não carregou completamente.")
    source = rtc.VideoSource(16, 16)
    asyncio.run(source.aclose())
    window.deleteLater()
    app.processEvents()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-installation"]:
        check_installation()
    else:
        sys.argv.insert(1, "client")
        main()
