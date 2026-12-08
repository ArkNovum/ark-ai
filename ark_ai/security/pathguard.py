"""Validación de rutas: solo se puede tocar lo que está dentro de carpetas autorizadas.

Defiende contra:
- path traversal  (../../etc/passwd)
- enlaces simbólicos que apuntan fuera de la carpeta autorizada
- carpetas y archivos sensibles (.ssh, .env, claves privadas, perfiles de navegador...)

Dónde cae una ruta RELATIVA (corrige el fallo de «se guarda en otra carpeta»):
1. si empieza por el nombre de una carpeta conocida del usuario («Escritorio», «Documents»...), se usa esa;
2. si no, se usa `base` (la carpeta de guardado que eligió el usuario);
3. solo si no hay `base`, la primera carpeta autorizada.
"""
from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Iterable

SENSITIVE_NAMES = {
    ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".password-store",
    ".mozilla", ".thunderbird", ".pki", "keyrings",
    # navegadores y gestores de contraseñas
    "google-chrome", "chromium", "BraveSoftware", "vivaldi", "opera", "microsoft-edge",
    "Bitwarden", "KeePassXC", ".config/gcloud",
    # carteras y credenciales de desarrollo
    ".bitcoin", ".electrum", ".ethereum", ".azure", ".terraform.d",
}
# Windows: credenciales, claves de DPAPI y perfiles de navegadores.
WIN_SENSITIVE_NAMES = {"Credentials", "Protect", "Vault", "User Data", "Mozilla", "Brave-Browser"}
# Archivos sensibles por nombre (patrones tipo shell, sin distinguir mayúsculas).
SENSITIVE_FILE_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*.keystore", "*.jks",
    "id_rsa", "id_rsa.*", "id_ed25519", "id_ed25519.*", "id_ecdsa", "id_dsa",
    ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", ".my.cnf",
    "credentials", "credentials.json", "secrets.json", "secrets.yml", "secrets.yaml",
    "shadow", "passwd", "*.ovpn", "wallet.dat", "*.gpg", "*.asc",
)

# Nombres en español/inglés que el usuario dice en voz alta -> clave XDG.
FOLDER_ALIASES = {
    "escritorio": "DESKTOP", "desktop": "DESKTOP",
    "documentos": "DOCUMENTS", "documents": "DOCUMENTS",
    "descargas": "DOWNLOAD", "downloads": "DOWNLOAD",
    "imagenes": "PICTURES", "imágenes": "PICTURES", "pictures": "PICTURES",
    "musica": "MUSIC", "música": "MUSIC", "music": "MUSIC",
    "videos": "VIDEOS", "vídeos": "VIDEOS",
}


class PathDenied(Exception):
    """La ruta no está permitida (el mensaje se le puede mostrar al usuario)."""


def _within(child: Path, root: Path) -> bool:
    return child == root or root in child.parents


def xdg_user_dir(key: str) -> Path | None:
    """Carpeta de usuario (DESKTOP, DOCUMENTS...) leída de ~/.config/user-dirs.dirs."""
    home = Path(os.environ.get("HOME") or Path.home())
    conf = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
    try:
        text = conf.read_text(encoding="utf-8")
    except OSError:
        text = ""
    m = re.search(rf'^XDG_{key}_DIR="?([^"\n]+)"?', text, re.M)
    if m:
        return Path(m.group(1).replace("$HOME", str(home)))
    fallback = {"DESKTOP": "Desktop", "DOCUMENTS": "Documents", "DOWNLOAD": "Downloads",
                "PICTURES": "Pictures", "MUSIC": "Music", "VIDEOS": "Videos"}.get(key)
    return home / fallback if fallback else None


def _expand_alias(p: Path) -> Path:
    """«Escritorio/informe.docx» -> <carpeta de escritorio real>/informe.docx (solo rutas relativas)."""
    if p.is_absolute() or not p.parts:
        return p
    key = FOLDER_ALIASES.get(p.parts[0].lower())
    target = xdg_user_dir(key) if key else None
    if target is None:
        return p
    return target.joinpath(*p.parts[1:])


def is_sensitive(real: Path) -> bool:
    parts = set(real.parts)
    if SENSITIVE_NAMES & parts:
        return True
    if os.name == "nt" and WIN_SENSITIVE_NAMES & parts:
        return True
    joined = "/".join(real.parts)
    if any(("/" in n and f"/{n}/" in joined + "/") for n in SENSITIVE_NAMES):
        return True
    name = real.name.lower()
    return any(fnmatch.fnmatch(name, pat.lower()) for pat in SENSITIVE_FILE_PATTERNS)


def resolve_allowed(
    raw: str,
    roots: Iterable[str],
    forbidden: Iterable[Path] = (),
    *,
    must_exist: bool = False,
    base: str | None = None,
) -> Path:
    roots = [r for r in roots]
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise PathDenied("Ruta no válida.")
    if not roots:
        raise PathDenied("No hay carpetas autorizadas. El usuario debe añadir una en Ajustes.")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = _expand_alias(p)
    if not p.is_absolute():
        start = base if base and any(Path(os.path.realpath(base)) == Path(os.path.realpath(r))
                                     or Path(os.path.realpath(r)) in Path(os.path.realpath(base)).parents
                                     for r in roots) else roots[0]
        p = Path(start) / p
    real = Path(os.path.realpath(p))  # resuelve '..' y enlaces simbólicos
    root_reals = [Path(os.path.realpath(r)) for r in roots]
    if not any(_within(real, r) for r in root_reals):
        allowed = ", ".join(roots)
        raise PathDenied(f"Esa ruta está fuera de las carpetas autorizadas ({allowed}).")
    for f in forbidden:
        if _within(real, Path(os.path.realpath(f))):
            raise PathDenied("Esa ruta es interna de ARK AI y está protegida.")
    if is_sensitive(real):
        raise PathDenied("Esa ruta contiene credenciales o datos sensibles y está protegida.")
    if must_exist and not real.exists():
        raise PathDenied("La ruta no existe.")
    return real


# --- Lugares donde escribir daría persistencia o control sobre el equipo (aunque estén en una carpeta autorizada)
WRITE_PROTECTED_NAMES = {".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".profile", ".zshrc",
                         ".zprofile", ".zshenv", ".xprofile", ".xinitrc", ".xsession", "authorized_keys"}
WRITE_PROTECTED_DIRS = (".config/autostart", ".config/systemd", ".config/fish", ".local/share/applications",
                        ".local/bin", ".config/environment.d")
WRITE_PROTECTED_SUFFIXES = {".desktop", ".service", ".timer", ".socket"}


# Windows: scripts y accesos que se ejecutan solos, y la carpeta de Inicio.
WIN_WRITE_PROTECTED_SUFFIXES = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".lnk", ".reg",
                                ".scr", ".pif", ".msi", ".dll", ".sys", ".exe", ".com", ".hta", ".url"}
WIN_WRITE_PROTECTED_DIRS = ("appdata/roaming/microsoft/windows/start menu", "programdata/microsoft/windows/start menu")


def check_write_target(real: Path) -> None:
    """Impide que el asistente cree archivos que se ejecutan solos (autoarranque, scripts de inicio, servicios)."""
    joined = "/".join(real.parts) + "/"
    protected_suffixes = WRITE_PROTECTED_SUFFIXES
    protected_dirs = WRITE_PROTECTED_DIRS
    if os.name == "nt":
        joined = joined.lower().replace("\\", "/")
        protected_suffixes = WRITE_PROTECTED_SUFFIXES | WIN_WRITE_PROTECTED_SUFFIXES
        protected_dirs = WRITE_PROTECTED_DIRS + WIN_WRITE_PROTECTED_DIRS
    if (real.name in WRITE_PROTECTED_NAMES or real.suffix.lower() in protected_suffixes
            or any(f"/{d}/" in joined for d in protected_dirs)):
        raise PathDenied("Por seguridad no escribo archivos de arranque, servicios ni configuración del "
                         "sistema. Guarda el archivo en otra ubicación.")
