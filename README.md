# ARK AI

Asistente de IA personal de escritorio para **Linux**. Tú le pones nombre, decides cómo te llama y cómo se comporta,
y eliges su cerebro: un modelo **local con Ollama** o un servicio **en la nube con tu propia clave de API**
(OpenAI, Anthropic, Google, Grok/xAI u otro compatible con OpenAI).

Tiene dos formas de verlo, ambas con **el mismo cerebro, memoria y ajustes**:

- **Chat**: ventana normal (`ark-ai chat`).
- **Modo asistente**: un orbe flotante (esfera de energía, sin logo) que habla: se deforma y late con el volumen
  de su voz, lanza ondas y un ecualizador circular, y sigue activo aunque cierres el chat (`ark-ai orb`).
  Si le hablas con el micrófono, te responde con voz; en el menú (clic derecho) puedes activar/desactivar
  «Responder con voz» y usar «Probar la voz».

## Instalación

Necesitas Linux de 64 bits con Python 3.11 o superior y conexión a internet. **Extrae el .zip y ejecuta:**

```bash
bash install.sh               # instala (sin sudo); también sirve para actualizar
ark-ai                        # abre el chat; la primera vez aparece el asistente de bienvenida
ark-ai doctor                 # revisa que todo esté bien
```

El instalador crea un entorno aislado en `~/.local/share/ark-ai`, instala las librerías de Python
(`requirements.txt`), copia la voz en español, descarga el modelo del micrófono (Whisper), **Ollama** y el modelo de
IA básico **`qwen3.5:4b`** (unos 3,4 GB), y deja todo configurado. ARK AI usa **su propio Ollama (puerto 11435)**, así
que no choca con un Ollama que ya tengas. Si la descarga se corta, vuelve a ejecutar `bash install.sh` y continúa.

- **Actualizar**: reemplaza la carpeta por la nueva y ejecuta otra vez `bash install.sh`. Se conservan tus
  conversaciones, ajustes, claves y modelos ya descargados.
- **Desinstalar**: `bash install.sh --uninstall` (tus datos solo se borran si escribes BORRAR).
- **Otro modelo**: `ARK_MODEL=otro:tag bash install.sh`. Micrófono más preciso: `ARK_WHISPER=small bash install.sh`.
  GPU AMD: `ARK_OLLAMA_ROCM=1 bash install.sh`.

## Windows

La versión de Windows se construye en GitHub (no hace falta tener Windows para generarla):

1. Sube esta carpeta a un repositorio de GitHub (la voz pesa ~60 MB; GitHub lo permite).
2. Ve a **Actions → Construir instalador de Windows → Run workflow**. Tarda unos 15-25 minutos.
   (Con una etiqueta `v1.3.0` el workflow también crea un *Release* con el instalador adjunto.)
3. Descarga `ARK-AI-Setup-<versión>.exe` desde **Artifacts** (o desde el Release) y ejecútalo.

El instalador no pide administrador. Instala el programa, descarga Ollama y el modelo de IA `qwen3.5:4b`
(~3,4 GB, necesita internet) y deja el acceso en el menú Inicio. Si la descarga se corta, abre
**Completar instalación de ARK AI** desde el menú Inicio. Los datos quedan en `%LOCALAPPDATA%\ark-ai`.

Diferencias con Linux: la conexión entre ventanas y cerebro usa un puerto local (127.0.0.1) protegido con una
clave; el micrófono se graba con `sounddevice`; la voz suena con el reproductor de Windows; el arranque
automático usa la clave `Run` del registro del usuario; cambiar el volumen del sistema aún no está disponible.

Opcionales que el instalador solo avisa si faltan (nunca instala nada solo): `ffmpeg` (análisis de video) y
`arecord`/`parecord` (grabar con el micrófono).

## Primer uso

El asistente de bienvenida te pide, en orden:
1. **Nombre** del asistente, **cómo te llama**, tono, personalidad, reglas de estilo e idioma.
2. **Cerebro**:
   - *Local*: detecta los modelos de **Ollama** que ya tienes descargados (con su tamaño y un aviso si no caben en tu GPU).
   - *Nube*: eliges el servicio, pegas tu clave, cargas la lista de modelos y pruebas la conexión.
3. **Permisos**: carpetas que puede leer/escribir, aplicaciones que puede abrir, internet, y si quieres **arranque
   automático** (opcional, con tu consentimiento).

En Kubuntu, la lista de aplicaciones se carga desde los lanzadores `.desktop` instalados. ARK AI solo podrá abrir
las que selecciones aquí. En el asistente inicial también puedes configurar voz y límites de uso.

Todo se puede volver a cambiar en **⚙ Ajustes**, cuando quieras. Los cambios de personalidad se aplican desde el
siguiente mensaje, sin reiniciar, y hay historial de versiones para restaurar una anterior.

## Comandos

| Comando | Qué hace |
|---|---|
| `ark-ai` / `ark-ai chat` | Ventana de chat |
| `ark-ai orb` | Orbe flotante (clic = hablar con el micrófono, arrastrar = mover, clic derecho = menú: voz, color, probar voz) |
| `ark-ai say "hola"` | Habla desde la terminal (también te pide confirmación aquí) |
| `ark-ai models` | Lista tus modelos de Ollama |
| `ark-ai status` / `stop` | Estado / apagar el cerebro |
| `ark-ai doctor` | Diagnóstico de la instalación |
| `ark-ai autostart on\|off\|status` | Arranque automático |
| `ark-ai unlock` | Desbloquea las claves (solo si no hay llavero del sistema) |
| `ark-ai reset` | Borra todos tus datos (pide escribir BORRAR) |
| `ark-ai privacy` | Qué datos se guardan, dónde, y qué sale de tu equipo (ver [PRIVACY.md](PRIVACY.md)) |
| `ark-ai export [archivo]` | Exporta tus conversaciones, recuerdos y auditoría a un JSON privado |

## Cómo está hecho

```
 [Chat]        [Figura flotante]          ← clientes (solo muestran cosas)
      \              /
   socket Unix local (permisos 600, sin puertos de red)
             |
   ┌─────────────────────────┐
   │ CEREBRO (daemon)        │  proceso independiente: sigue vivo aunque cierres las ventanas
   │  agente · memoria       │
   │  herramientas+permisos  │──► proveedor de IA que tú elegiste (Ollama / nube)
   └─────────────────────────┘
```

```
ark_ai/
  core/        daemon, agente, prompt, personalidad, uso de tokens, tareas, diagnóstico
  providers/   openai_compat (OpenAI, Grok, Gemini, Ollama, otros) · anthropic · ollama · registro
  tools/       archivos · web · sistema · ilustración SVG · audio WAV · análisis de imagen/video
  security/    rutas permitidas · anti-SSRF · claves · permisos y confirmaciones · auditoría
  memory/      SQLite + migraciones versionadas · hechos · conversaciones
  media/       voz→texto (faster-whisper) · texto→voz (Piper) · visión local · video (ffmpeg)
  ipc/         protocolo, servidor y clientes del socket
  linux/       arranque automático (systemd de usuario + XDG autostart)
  net/         HTTP con la biblioteca estándar (sin dependencias)
  ui/          figura, chat, asistente de bienvenida, ajustes (PySide6)
```

El núcleo usa **la biblioteca estándar de Python**; la interfaz y el almacenamiento de claves usan PySide6,
keyring y cryptography. El instalador completo añade faster-whisper y piper-tts dentro del mismo entorno virtual.

## Seguridad (qué hace y qué no)

- **Claves de API**: llavero del sistema; si no hay, archivo cifrado (scrypt + Fernet, permisos 600) con
  contraseña maestra que **no se guarda**. Nunca van a logs, historial ni a la interfaz (la UI solo sabe si hay clave).
- **Permisos**: lectura = automática dentro de carpetas autorizadas. Crear archivos, generar multimedia, abrir
  apps/enlaces o cambiar el volumen = **siempre pide confirmación**. Sin ventana abierta o sin respuesta = **NO**.
- **Carpetas**: se resuelve la ruta real (anti `../` y anti enlaces simbólicos); `.ssh`, `.gnupg` y los datos de
  ARK AI están bloqueados aunque estén dentro de una carpeta autorizada.
- **Prompt injection**: todo lo que viene de la web o de archivos va marcado como *dato no confiable*; el modelo
  solo *pide* herramientas y el código decide. Si una acción se pide tras leer contenido externo, la confirmación
  lo advierte. La personalidad **no puede** anular el bloque de seguridad (vive en el código).
- **Web**: bloquea localhost y redes privadas (anti-SSRF), valida cada redirección y se conecta a la IP ya validada.
- **Socket**: carpeta 700, socket 600, se verifica el usuario de cada conexión y hay límite de tamaño por mensaje.
- **Sin shell**: no hay ejecución libre de comandos; solo una lista blanca de acciones.
- **Sin telemetría**: lo único que sale del equipo es lo que va al proveedor de IA que elegiste.
- **Auditoría**: cada herramienta ejecutada o denegada queda en un registro local (con secretos censurados).
- **Memoria**: los resúmenes automáticos se forman solo con mensajes de conversaciones y se guardan localmente en
  SQLite. Se envían al proveedor elegido como contexto al abrir otro chat. Borrar la conversación elimina su resumen.
- **Dónde se guarda cada archivo**: el asistente conoce tus carpetas autorizadas y la *carpeta de guardado* (Ajustes →
  Permisos). Antes de aceptar ves la ruta exacta, avisos (p. ej. «ya existe, se reemplazará») y puedes pulsar
  **Cambiar ubicación…**. Los errores (formato inválido, archivo existente) se detectan *antes* de molestarte.
  Se escribe de forma atómica (nunca queda un archivo a medias) y no se escriben archivos de arranque/servicios.
- **Privacidad**: con un proveedor en la nube se te pregunta antes de enviarle el contenido de tus archivos; las claves y
  contraseñas que aparezcan en ellos se censuran; puedes borrar conversaciones antiguas automáticamente (retención).
- **Imágenes**: `create_vector_image` (SVG) exige describir lo pedido, muestra **vista previa** antes de guardar y rechaza
  dibujos triviales; con OpenAI, Grok o Gemini también hay `generate_image` (imágenes reales; puede tener costo).
- **Archivos**: crea formatos de texto habituales (TXT, Markdown, CSV, JSON, HTML) y documentos reales PDF, DOCX,
  PPTX, XLSX y ODT (los formatos antiguos .ppt/.doc/.xls se rechazan con un aviso claro). También produce ilustraciones vectoriales SVG y audio WAV con Piper. La generación de
  audio requiere un modelo Piper configurado; ambos tipos de archivo requieren autorizar una carpeta y confirmar
  cada escritura. El análisis de imágenes/video usa el modelo local de visión configurado.
- **Instalación**: `install.sh` no usa sudo y solo escribe dentro de tu carpeta de usuario. Solo necesita internet
  durante la instalación; después ARK AI funciona sin conexión con el modelo local.
- **Respuestas directas**: la opción del cerebro pide respuestas sin mostrar razonamiento paso a paso. Es una
  instrucción de prompt; algunos proveedores/modelos tienen controles propios y pueden no respetarla.

**Riesgos que quedan** (sé consciente de ellos): un proveedor en la nube recibe lo que le escribes y lo que las
herramientas le devuelven; un modelo local pequeño puede obedecer peor las reglas; el buscador DuckDuckGo se lee
de su página HTML y puede cambiar sin aviso; los servicios en la nube pueden cobrarte (usa los límites de tokens).

## Datos y limpieza

- Base de datos SQLite con **migraciones versionadas** (`ark_ai/memory/migrations`), primer arranque = estado limpio.
- Las tareas que quedaron "en ejecución" por un cierre brusco pasan a **"interrumpida"** al abrir y **no se repiten
  solas**: solo se te avisa. Abrir el programa nunca falla por una tarea previa.
- Las pruebas usan SIEMPRE carpetas temporales (variable `ARK_AI_HOME`); nunca tocan tus datos.
- `ark-ai reset` o Ajustes → Sistema → *Restablecer* borran todo (con confirmación).

## Arranque automático

Desde el asistente de bienvenida o `ark-ai autostart on`: servicio de usuario de systemd para el cerebro
(`ark-ai.service`) + entrada XDG autostart para la figura. Sin root. En distros sin systemd, la figura arranca
el cerebro por sí sola. `ark-ai autostart off` lo quita.

## Notas de Wayland (KDE/GNOME)

La transparencia y mover la figura funcionan. **"Siempre encima"** depende del compositor: en KDE Plasma puedes
forzarlo con una regla de ventana (Ajustes del sistema → Reglas de ventana → "Mantener por encima"); en GNOME es
más restrictivo. Si no queda encima de otras ventanas, esa es la causa.

## Memoria de video/GPU (4 GB de VRAM)

Ningún módulo exige GPU: la voz a texto usa CPU (int8), Piper corre en CPU y la figura se dibuja con CPU. Los
modelos de Ollama son lo único pesado: `ark-ai models` te dice si cada uno cabe en tu GPU.

## Pruebas

```bash
python -m unittest discover -s tests -t .
```
Cubre base de datos, ajustes, seguridad, proveedores (con servidores falsos), herramientas, el cerebro de punta a
punta por el socket real, un ciclo de vida con procesos reales y una prueba de humo de la interfaz.

**Lo que NO se pudo probar automáticamente**: la apariencia real de las ventanas (se hizo prueba de humo con
PySide6 simulado; si tienes PySide6 instalado la misma prueba abre las ventanas de verdad en modo `offscreen`),
llamadas reales a OpenAI/Anthropic/Google/xAI/Ollama, Piper, faster-whisper, el micrófono, `systemctl` real y el
comportamiento de Wayland. Esos puntos hay que validarlos en tu equipo.

## Añadir otro proveedor

Si es compatible con OpenAI, no hace falta código: usa «Otro compatible con OpenAI» y pon su dirección base. Para
uno con API propia, crea una clase que implemente `Provider` (`providers/base.py`) y regístrala en `providers/registry.py`.
