#!/usr/bin/env bash
# Instalador de ARK AI para Linux (x86_64). Sin sudo: todo queda dentro de tu carpeta de usuario.
#
#   bash install.sh               instala (o actualiza, conservando tus conversaciones, ajustes y claves)
#   bash install.sh --uninstall   desinstala
#
# Necesita internet: descarga las librerías de Python, Ollama y el modelo de IA (qwen3.5:4b, ~3,4 GB).
# Variables opcionales:
#   ARK_MODEL=qwen3.5:4b   modelo de IA a descargar
#   ARK_WHISPER=base       modelo del micrófono: tiny | base | small | medium
#   ARK_OLLAMA_ROCM=1      añade soporte para GPU AMD
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

MODEL="${ARK_MODEL:-qwen3.5:4b}"
WHISPER="${ARK_WHISPER:-base}"
OLLAMA_URL="${ARK_OLLAMA_URL:-https://github.com/ollama/ollama/releases/latest/download}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/ark-ai"
VENV="$DATA/venv"
OLLAMA_DIR="$DATA/ollama"
OLLAMA_PORT=11435   # el Ollama de ARK AI no choca con uno que ya tengas (11434)

say()  { printf '→ %s\n' "$*"; }
ok()   { printf '✔ %s\n' "$*"; }
warn() { printf '! %s\n' "$*" >&2; }
die()  { printf '✘ %s\n' "$*" >&2; exit 1; }

[[ "$(uname -s)" == "Linux" ]]  || die "ARK AI es para Linux."
[[ "$EUID" -ne 0 ]]             || die "No lo ejecutes como root ni con sudo: ARK AI se instala en tu usuario."

stop_ark() {
  [[ -x "$VENV/bin/ark-ai" ]] && "$VENV/bin/ark-ai" stop >/dev/null 2>&1 || true
  pkill -f 'ark[-_]ai orb' >/dev/null 2>&1 || true
  pkill -f "$OLLAMA_DIR/bin/ollama serve" >/dev/null 2>&1 || true
}

# ---------------------------------------------------------------- desinstalar
if [[ "${1:-}" == "--uninstall" ]]; then
  [[ -x "$VENV/bin/ark-ai" ]] && "$VENV/bin/ark-ai" autostart off >/dev/null 2>&1 || true
  stop_ark
  rm -f "$HOME/.local/bin/ark-ai" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/ark-ai.desktop"
  rm -rf "$VENV" "$OLLAMA_DIR" "$DATA/models"   # programa y modelos: se pueden volver a instalar
  ok "Programa y modelos desinstalados."
  read -r -p "¿Borrar también TUS DATOS (conversaciones y claves cifradas)? Escribe BORRAR para confirmar: " ans
  if [[ "$ans" == "BORRAR" ]]; then
    rm -rf "$DATA" "${XDG_CONFIG_HOME:-$HOME/.config}/ark-ai"
    ok "Datos borrados. (Las claves del llavero del sistema se quitan con 'ark-ai reset' ANTES de desinstalar.)"
  else
    echo "Tus datos se conservaron en $DATA"
  fi
  exit 0
fi
[[ -z "${1:-}" ]] || die "Opción desconocida: $1  (usa: bash install.sh  o  bash install.sh --uninstall)"

# ---------------------------------------------------------------- requisitos
[[ "$(uname -m)" == "x86_64" ]] || die "Este instalador es para PCs de 64 bits (x86_64)."
command -v curl >/dev/null 2>&1 || die "Falta 'curl' (en Kubuntu: sudo apt install curl)."
command -v tar  >/dev/null 2>&1 || die "Falta 'tar'."
[[ -d "$HERE/ark_ai" && -f "$HERE/pyproject.toml" ]] || die "Ejecuta este script desde la carpeta ark-ai."
ls "$HERE"/voices/*.onnx >/dev/null 2>&1 || die "Falta la voz en la carpeta voices/."
curl -fsI --max-time 15 https://pypi.org >/dev/null || die "No hay conexión a internet (se necesita para descargar las librerías y el modelo)."

mkdir -p "$DATA"; chmod 700 "$DATA"
avail_kb=$(df -Pk "$DATA" | awk 'NR == 2 {print $4}')
(( avail_kb > 8 * 1048576 )) || die "Falta espacio en disco: se necesitan unos 8 GB libres y hay $((avail_kb / 1048576)) GB."

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
trap 'die "La instalación se detuvo (línea $LINENO). Tus datos anteriores, si los había, no se tocaron. Vuelve a ejecutar: bash install.sh"' ERR

# ---------------------------------------------------------------- Python + librerías
stop_ark
# Orden de preferencia; si una versión no logra instalar las librerías se prueba la siguiente.
candidates=()
for v in 3.12 3.13 3.11 3.14; do candidates+=("python$v"); done
candidates+=(python3)

make_venv() {  # $1 = intérprete
  rm -rf "$VENV"
  if "$1" -m venv "$VENV" >/dev/null 2>&1; then return 0; fi
  # Sin python3-venv/ensurepip: se crea sin pip y se descarga pip.
  rm -rf "$VENV"
  "$1" -m venv --without-pip "$VENV" >/dev/null 2>&1 || return 1
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "$TMP/get-pip.py" && "$VENV/bin/python" "$TMP/get-pip.py" -q
}

PYVER=""; tried=0
for c in "${candidates[@]}"; do
  command -v "$c" >/dev/null 2>&1 || continue
  "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1 || continue
  tried=1
  say "Instalando librerías con $("$c" --version 2>&1) (interfaz, documentos, voz y micrófono; puede tardar unos minutos)…"
  if make_venv "$c" \
     && "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-warn-script-location \
          -r "$HERE/requirements.txt" >"$TMP/pip.log" 2>&1 \
     && "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-warn-script-location \
          --no-deps --force-reinstall "$HERE" >>"$TMP/pip.log" 2>&1; then
    PYVER="$("$VENV/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"; break
  fi
  warn "No pude instalar con $c; pruebo con otro Python…"; tail -n 5 "$TMP/pip.log" >&2 || true
done
rm -rf "$HERE/build" "$HERE"/*.egg-info
if [[ -z "$PYVER" ]]; then
  (( tried )) && die "No logré instalar las librerías (revisa tu conexión). Detalle: $(tail -n 3 "$TMP/pip.log" 2>/dev/null)"
  die "Necesitas Python 3.11 o superior (tu sistema trae: $(python3 --version 2>&1 || echo ninguno))."
fi
ok "Librerías instaladas (Python $PYVER)"

# ---------------------------------------------------------------- voz y micrófono
say "Copiando la voz en español…"
PIPER_DIR="$DATA/models/piper"
mkdir -p "$PIPER_DIR"
cp -a "$HERE"/voices/. "$PIPER_DIR"/
PIPER_MODEL="$(ls "$PIPER_DIR"/*.onnx 2>/dev/null | head -n 1 || true)"

WHISPER_DIR="$DATA/models/whisper/$WHISPER"
if [[ ! -s "$WHISPER_DIR/model.bin" ]]; then
  say "Descargando el modelo del micrófono ($WHISPER)…"
  "$VENV/bin/python" - "$WHISPER" "$WHISPER_DIR" <<'PYEOF' \
    || warn "No pude descargar el modelo del micrófono ahora; ARK AI lo intentará la primera vez que lo uses."
import sys
from faster_whisper import download_model
download_model(sys.argv[1], output_dir=sys.argv[2])
PYEOF
fi

# ---------------------------------------------------------------- Ollama (propio, sin sudo)
extract_ollama() {  # $1 = nombre base del archivo en la página de descargas
  if curl -fL --retry 3 -# -o "$TMP/ollama.tar.zst" "$OLLAMA_URL/$1.tar.zst" 2>/dev/null; then
    if command -v zstd >/dev/null 2>&1; then
      tar --zstd -xf "$TMP/ollama.tar.zst" -C "$OLLAMA_DIR"
    else  # sin zstd en el sistema: se descomprime con Python
      "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check zstandard
      "$VENV/bin/python" - "$TMP/ollama.tar.zst" "$OLLAMA_DIR" <<'PYEOF'
import sys, tarfile, zstandard
with open(sys.argv[1], "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as r:
    with tarfile.open(fileobj=r, mode="r|") as t:
        if hasattr(tarfile, "data_filter"):
            t.extractall(sys.argv[2], filter="data")
        else:
            t.extractall(sys.argv[2])
PYEOF
    fi
  elif curl -fL --retry 3 -# -o "$TMP/ollama.tgz" "$OLLAMA_URL/$1.tgz" 2>/dev/null; then
    tar -xzf "$TMP/ollama.tgz" -C "$OLLAMA_DIR"
  else
    return 1
  fi
}

mkdir -p "$OLLAMA_DIR/models"
if [[ -x "$OLLAMA_DIR/bin/ollama" ]]; then
  ok "Ollama ya estaba instalado"
else
  say "Descargando Ollama…"
  extract_ollama ollama-linux-amd64 || die "No pude descargar Ollama desde $OLLAMA_URL."
  if [[ "${ARK_OLLAMA_ROCM:-0}" == 1 ]]; then extract_ollama ollama-linux-amd64-rocm || warn "Sin soporte para GPU AMD."; fi
  [[ -x "$OLLAMA_DIR/bin/ollama" ]] || die "El archivo de Ollama no trae bin/ollama."
  chmod 755 "$OLLAMA_DIR/bin/ollama"
fi
chmod -R go-rwx "$DATA/models" "$OLLAMA_DIR"

# ---------------------------------------------------------------- ajustes iniciales
# Solo rellena lo que está vacío: si ya tenías otro cerebro o modelo configurado, no se cambia.
"$VENV/bin/python" - "$PIPER_MODEL" "$WHISPER" "$MODEL" <<'PYEOF'
import sys

from ark_ai import paths
from ark_ai.config.settings import Settings
from ark_ai.linux import ollama_local
from ark_ai.memory.db import Database

piper, whisper, model = sys.argv[1:4]
db = Database(paths.db_path())
db.migrate()
s = Settings(db)
updates = {"base_urls": {"ollama": ollama_local.BUNDLED_URL}, "stt_model": whisper}
if not s.get("provider"):
    updates["provider"] = "ollama"
if s.get("provider") in ("", "ollama") and not (s.get("models") or {}).get("ollama"):
    updates["models"] = {**(s.get("models") or {}), "ollama": model}
if piper:
    if not s.get("piper_model"):
        updates["piper_model"] = piper
    updates["tts_enabled"] = True
s.update(updates)
db.close()
PYEOF

# ---------------------------------------------------------------- modelo de IA
export OLLAMA_MODELS="$OLLAMA_DIR/models" OLLAMA_HOST="127.0.0.1:$OLLAMA_PORT"
"$VENV/bin/python" -c 'import sys; from ark_ai.linux import ollama_local as o; sys.exit(0 if o.ensure_running() else 1)' \
  || die "Ollama no arrancó (registro: $OLLAMA_DIR/ollama.log)."
if "$OLLAMA_DIR/bin/ollama" list 2>/dev/null | awk 'NR > 1 {print $1}' | grep -qx "$MODEL"; then
  ok "El modelo $MODEL ya estaba descargado"
else
  say "Descargando el modelo de IA $MODEL (unos 3,4 GB; si se corta, vuelve a ejecutar este script y continúa)…"
  pulled=0
  for _ in 1 2 3; do
    "$OLLAMA_DIR/bin/ollama" pull "$MODEL" && { pulled=1; break; }
    warn "Falló la descarga; reintentando…"; sleep 3
  done
  (( pulled )) || { "$VENV/bin/python" -c 'from ark_ai.linux import ollama_local as o; o.stop()' || true
                    die "No pude descargar $MODEL. Revisa tu conexión y vuelve a ejecutar: bash install.sh"; }
fi
MODELS="$("$OLLAMA_DIR/bin/ollama" list | awk 'NR > 1 {print $1}' | paste -sd, -)"
"$VENV/bin/python" -c 'from ark_ai.linux import ollama_local as o; o.stop()' || true
unset OLLAMA_MODELS OLLAMA_HOST
ok "Ollama funciona con: $MODELS"

# ---------------------------------------------------------------- acceso directo
mkdir -p "$HOME/.local/bin"
ln -sf "$VENV/bin/ark-ai" "$HOME/.local/bin/ark-ai"
"$VENV/bin/ark-ai" desktop-entry >/dev/null

# Avisos opcionales (nunca se instala nada solo)
command -v ffmpeg >/dev/null 2>&1 || warn "ffmpeg no está en tu sistema: solo afecta al análisis de video (lo demás funciona)."
{ command -v arecord >/dev/null 2>&1 || command -v parecord >/dev/null 2>&1; } \
  || warn "No encuentro arecord ni parecord: el micrófono no podrá grabar hasta que existan."
{ command -v paplay >/dev/null 2>&1 || command -v pw-play >/dev/null 2>&1 || command -v aplay >/dev/null 2>&1; } \
  || warn "No encuentro paplay, pw-play ni aplay: sin uno de ellos no puede sonar la voz."

echo
ok "ARK AI instalado. Ábrelo desde el menú de aplicaciones o escribe: ark-ai"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "  (Si 'ark-ai' no se reconoce, cierra sesión y vuelve a entrar, o usa el menú.)" ;; esac
echo "  Para actualizar: reemplaza esta carpeta por la nueva y ejecuta otra vez  bash install.sh"
echo "  Ya puedes borrar esta carpeta si necesitas espacio: todo quedó copiado en $DATA"
echo
