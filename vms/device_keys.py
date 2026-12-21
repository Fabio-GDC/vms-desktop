"""A chave privada de cada ativação fica no cofre local do usuário."""
import hashlib
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSysInfo


def vault():
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        backend = WinVaultKeyring()
        backend.persist = "local machine"
        return backend
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
        return Keyring()
    from keyring.backends.SecretService import Keyring
    return Keyring()


def entry(public_key):
    machine = bytes(QSysInfo.machineUniqueId())
    if not machine:
        raise ValueError("Não foi possível identificar esta máquina.")
    # O identificador do sistema nunca sai da máquina.
    fingerprint = hashlib.sha256(machine + bytes.fromhex(public_key)).hexdigest()
    return "Spuzzle VMS " + fingerprint, "cliente"


def create_key():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw().hex()
    try:
        vault().set_password(*entry(public), private.private_bytes_raw().hex())
    except Exception as exc:
        raise ValueError("Não foi possível salvar a chave no cofre do sistema. Verifique o acesso.") from exc
    return public


def remove_key(public):
    if public:
        try:
            vault().delete_password(*entry(public))
        except Exception as exc:
            raise ValueError("Não foi possível apagar a chave local. Revogue o acesso no servidor.") from exc


def sign(public, message):
    try:
        value = vault().get_password(*entry(public))
        private = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(value))
    except Exception as exc:
        raise ValueError("Chave indisponível nesta máquina. Confira o cofre ou ative uma nova chave.") from exc
    return private.sign(message).hex()
