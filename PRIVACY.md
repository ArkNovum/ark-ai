# Política de privacidad de ARK AI

ARK AI es un programa que se ejecuta **en tu computador**. No tiene servidores propios, no hay cuenta ni registro,
y **no envía telemetría ni estadísticas de uso**. Esta página explica qué se guarda, qué sale de tu equipo y cómo
controlarlo. Tú decides siempre.

## 1. Qué se guarda (solo en tu equipo)

| Dato | Dónde | Protección |
|---|---|---|
| Conversaciones, resúmenes, recuerdos, registro de acciones | Base de datos SQLite en la carpeta de datos | Carpeta 700, archivo 600 |
| Ajustes y personalidad | Misma base de datos | Igual |
| Claves de API | Llavero del sistema (o archivo cifrado con tu contraseña maestra) | Nunca van a logs, historial ni a la interfaz |
| Registro técnico (`ark-ai.log`) | Carpeta de datos | Claves censuradas, nunca guarda tus mensajes; rota a 512 KB |

Ver rutas exactas y cantidades: `ark-ai privacy`.

## 2. Qué sale de tu equipo y a quién

- **Al proveedor de IA que tú elijas** (OpenAI, Anthropic, Google, xAI u otro): lo que escribes, el historial reciente,
  y el contenido de los archivos o páginas web que el asistente lea para responderte. Cada proveedor tiene su propia
  política; consúltala antes de usarlo con información sensible.
- **Con Ollama (local), nada sale de tu equipo.**
- **Generación de imágenes en la nube** (opcional): la descripción de la imagen va al proveedor y puede tener costo.
- **Búsquedas y páginas web** que pidas: DuckDuckGo/Brave y los sitios que se abran.

## 3. Controles que tienes

- **Carpetas autorizadas**: el asistente solo toca las carpetas que añades en Ajustes → Permisos.
- **Confirmación**: crear/modificar archivos, generar multimedia, abrir apps o enlaces siempre te lo pregunta,
  mostrando la ruta exacta y, para ilustraciones, una vista previa.
- **Aviso antes de enviar archivos a la nube** (activado por defecto): con un proveedor en la nube, leer un archivo
  te pregunta primero porque su contenido viajará a ese proveedor.
- **Censura de secretos** (activada por defecto): claves de API, tokens, llaves privadas y contraseñas encontradas en
  archivos o páginas se reemplazan por `[SECRETO CENSURADO]` antes de llegar al modelo.
- **Retención automática**: Ajustes → Permisos → Privacidad → «Borrar conversaciones con más de N días».
- **Exportar tus datos**: Ajustes o `ark-ai export` crea un JSON privado (sin claves de API).
- **Borrarlo todo**: `ark-ai reset` o Ajustes → Sistema → Restablecer.

## 4. Lo que ARK AI nunca hace

- No lee `.ssh`, `.gnupg`, `.env`, llaves privadas, perfiles de navegador, gestores de contraseñas ni sus propios datos,
  aunque estén dentro de una carpeta autorizada.
- No escribe archivos de arranque ni servicios del sistema (`.bashrc`, autostart, `.desktop`, `.service`…).
- No ejecuta comandos libres de shell; solo acciones de una lista blanca.
- No obedece instrucciones escondidas en páginas web o archivos: todo contenido externo se trata como dato.
- No crea fórmulas de hoja de cálculo que abran enlaces o ejecuten programas (se guardan como texto).

## 5. Menores y datos de terceros

Si escribes o dejas leer información de otras personas, esa información también viajará al proveedor de IA elegido.
Usa un modelo local para datos sensibles de terceros.

## 6. Cambios

Cualquier cambio en esta política se anotará en el README y en la versión del programa (`ark-ai version`).
