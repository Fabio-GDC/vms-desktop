"""Ponto de entrada do Cliente Infinity distribuído para Windows."""
import asyncio
import os
import sys
from argparse import Namespace

from livekit import rtc
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtWidgets import QApplication

from vms.desktop import ClientLogin, main
from vms import device_keys, theme


def check_installation():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    theme.install(app)
    if theme.logo().isNull():
        raise RuntimeError("O pacote do Infinity não contém o logo.")
    args = Namespace(url="ws://127.0.0.1:7880", token="", viewer_token="")
    window = ClientLogin(args, auto=False)
    if window.window_client is not None or not window.pair.isEnabled():
        raise RuntimeError("A janela do cliente não carregou completamente.")
    public = device_keys.create_key()
    try:
        message = b"VMS installation check"
        signature = bytes.fromhex(device_keys.sign(public, message))
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(signature, message)
    finally:
        device_keys.remove_key(public)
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
