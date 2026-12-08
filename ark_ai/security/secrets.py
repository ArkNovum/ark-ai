"""Almacén de claves de API.

1) Preferido: el llavero del sistema (Secret Service / KWallet) vía `keyring`.
2) Respaldo: archivo cifrado (scrypt + Fernet) con permisos 600 y una contraseña
   maestra elegida por el usuario. La contraseña NO se guarda en ningún sitio, por
   eso este modo empieza "bloqueado" tras cada arranque hasta que el usuario la escribe.

Las claves nunca se escriben en logs, historial ni base de datos.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

SERVICE = "ark-ai"


class SecretsError(Exception):
    pass


class SecretsLocked(SecretsError):
    """Hay que desbloquear el almacén con la contraseña maestra."""


class SecretStore(Protocol):
    backend: str

    def is_locked(self) -> bool: ...
    def unlock(self, passphrase: str) -> None: ...
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...
    def names(self) -> list[str]: ...
    def wipe(self) -> None: ...


# ----------------------------------------------------------------- llavero
class KeyringStore:
    backend = "llavero del sistema"
    INDEX = "__index__"

    def __init__(self, keyring_module):
        self._kr = keyring_module

    def is_locked(self) -> bool:
        return False

    def unlock(self, passphrase: str) -> None:  # no hace falta
        return None

    def _index(self) -> list[str]:
        raw = self._kr.get_password(SERVICE, self.INDEX)
        return json.loads(raw) if raw else []

    def get(self, name: str) -> str | None:
        return self._kr.get_password(SERVICE, name)

    def set(self, name: str, value: str) -> None:
        self._kr.set_password(SERVICE, name, value)
        idx = self._index()
        if name not in idx:
            idx.append(name)
            self._kr.set_password(SERVICE, self.INDEX, json.dumps(idx))

    def delete(self, name: str) -> None:
        try:
            self._kr.delete_password(SERVICE, name)
        except Exception:
            pass
        idx = [n for n in self._index() if n != name]
        self._kr.set_password(SERVICE, self.INDEX, json.dumps(idx))

    def names(self) -> list[str]:
        return self._index()

    def wipe(self) -> None:
        for n in self._index():
            self.delete(n)


# --------------------------------------------------------- archivo cifrado
class EncryptedFileStore:
    backend = "archivo cifrado"

    def __init__(self, path: Path):
        self.path = Path(path)
        self._data: dict[str, str] | None = None
        self._key: bytes | None = None
        self._salt: bytes | None = None

    def is_locked(self) -> bool:
        return self._data is None

    @staticmethod
    def _derive(passphrase: str, salt: bytes) -> bytes:
        raw = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2**15, r=8, p=1,
                             maxmem=64 * 1024 * 1024, dklen=32)
        return base64.urlsafe_b64encode(raw)

    def unlock(self, passphrase: str) -> None:
        from cryptography.fernet import Fernet, InvalidToken

        if not passphrase or len(passphrase) < 8:
            raise SecretsError("La contraseña maestra debe tener al menos 8 caracteres.")
        if self.path.exists():
            blob = json.loads(self.path.read_text("utf-8"))
            salt = base64.b64decode(blob["salt"])
            key = self._derive(passphrase, salt)
            try:
                plain = Fernet(key).decrypt(blob["token"].encode())
            except InvalidToken as e:
                raise SecretsError("Contraseña maestra incorrecta.") from e
            self._data = json.loads(plain)
            self._key, self._salt = key, salt
        else:  # primera vez: se crea con esta contraseña
            self._salt = os.urandom(16)
            self._key = self._derive(passphrase, self._salt)
            self._data = {}
            self._save()

    def _save(self) -> None:
        from cryptography.fernet import Fernet

        assert self._data is not None and self._key and self._salt
        token = Fernet(self._key).encrypt(json.dumps(self._data).encode()).decode()
        blob = json.dumps({"v": 1, "salt": base64.b64encode(self._salt).decode(), "token": token})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".secrets-")
        try:
            if hasattr(os, "fchmod"):  # Windows no lo tiene; ahí la carpeta del perfil ya es privada
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(blob)
            os.replace(tmp, self.path)  # escritura atómica
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def _need(self) -> dict[str, str]:
        if self._data is None:
            raise SecretsLocked("El almacén de claves está bloqueado.")
        return self._data

    def get(self, name: str) -> str | None:
        return self._need().get(name)

    def set(self, name: str, value: str) -> None:
        self._need()[name] = value
        self._save()

    def delete(self, name: str) -> None:
        self._need().pop(name, None)
        self._save()

    def names(self) -> list[str]:
        return sorted(self._need())

    def wipe(self) -> None:
        self._data, self._key, self._salt = None, None, None
        if self.path.exists():
            self.path.unlink()


# ----------------------------------------------------------------- memoria
class MemorySecretStore:
    """Solo para pruebas: no escribe nada en disco."""

    backend = "memoria (pruebas)"

    def __init__(self) -> None:
        self._d: dict[str, str] = {}

    def is_locked(self) -> bool:
        return False

    def unlock(self, passphrase: str) -> None:
        return None

    def get(self, name: str) -> str | None:
        return self._d.get(name)

    def set(self, name: str, value: str) -> None:
        self._d[name] = value

    def delete(self, name: str) -> None:
        self._d.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self._d)

    def wipe(self) -> None:
        self._d.clear()


def open_store(file_path: Path) -> SecretStore:
    """Usa el llavero si funciona; si no, el archivo cifrado."""
    try:
        import keyring
        from keyring.backends import fail

        kr = keyring.get_keyring()
        if not isinstance(kr, fail.Keyring):
            keyring.get_password(SERVICE, "__probe__")  # comprueba que responde
            return KeyringStore(keyring)
    except Exception:
        pass
    return EncryptedFileStore(file_path)
