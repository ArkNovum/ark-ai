# -*- mode: python ; coding: utf-8 -*-
"""Empaqueta ARK AI para Windows con PyInstaller (carpeta con dos programas):

  ark-ai.exe      con consola: comandos («ark-ai.exe setup», «doctor», «stop»...)
  ark-ai-gui.exe  sin consola: ventanas (chat y orbe) y cerebro en segundo plano
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
ICON = str(ROOT / "packaging" / "ark-ai.ico")

datas, binaries, hiddenimports = [], [], []
# Paquetes con datos o bibliotecas nativas que PyInstaller no detecta solo (migraciones SQL, logo, voz de
# Piper con espeak-ng, modelo VAD de faster-whisper, CTranslate2, ONNX Runtime, PortAudio...).
for pkg in ("ark_ai", "piper_tts", "piper", "faster_whisper", "ctranslate2", "onnxruntime", "sounddevice", "_sounddevice_data"):
    try:
        d, b, h = collect_all(pkg)
    except Exception as exc:  # noqa: BLE001
        print(f"AVISO: no se pudo recoger {pkg}: {exc}")
        continue
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("keyring.backends")
hiddenimports += ["piper_tts.__main__", "win32ctypes.core", "ark_ai.windows.setup_win", "ark_ai.windows.autostart"]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "unittest.mock"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe_cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ark-ai", console=True, icon=ICON, upx=False)
exe_gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ark-ai-gui", console=False, icon=ICON, upx=False)

coll = COLLECT(exe_cli, exe_gui, a.binaries, a.datas, strip=False, upx=False, name="ark-ai")
