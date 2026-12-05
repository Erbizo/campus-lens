# campus-lens

[English](README.md) · **Español**

Asistente de estudio de solo lectura para cualquier campus Moodle, sobre
[Claude Code](https://claude.com/claude-code). Descarga tus cursos, materiales, tareas y fechas de
entrega, detecta qué ha cambiado desde la última vez, pasa los PDF, Word y PowerPoint a Markdown en el
que se puede buscar, y deja que Claude responda preguntas sobre ellos citando siempre archivo y
página.

**Nunca entrega nada**: el código solo puede llamar a funciones de Moodle que leen.

```
Tú → /due-soon → skill → tool MCP list_assignments → SQLite local → respuesta
```

## Qué necesita tu campus

Funciona con cualquier Moodle que deje entrar **con usuario y contraseña desde la app móvil**:

1. La **API móvil está activada** (la app oficial de Moodle funciona con tu campus).
2. El inicio de sesión **no es SSO**: escribes la contraseña en un formulario de Moodle, no en una
   página de Google, Microsoft o de tu universidad.

No hace falta averiguarlo a mano. `setup_campus.py` se lo pregunta a Moodle sin iniciar sesión, con la
función pública `tool_mobile_get_public_config`, y te dice si el campus no se puede usar y por qué.

## Instalación

Necesitas Python 3.12 o posterior y, para usarlo con Claude,
[Claude Code](https://claude.com/claude-code) y [uv](https://docs.astral.sh/uv/) (Claude Code
arranca el servidor MCP con uv).

```bash
git clone https://github.com/Erbizo/campus-lens.git
cd campus-lens
uv sync                  # instala las dependencias (el sync de uv, no el del campus)
uv run setup_campus.py   # elige tu campus e inicia sesión
```

Sin uv, con tu propio Python (`py` en Windows, `python3` en macOS y Linux):

```bash
py -m pip install -e .        # instala las dependencias; -e sigue usando esta carpeta
py setup_campus.py
py -m campus.command_line courses
```

Después de esa instalación, todos los comandos `uv run …` de este README funcionan igual con
`py …`.

`setup_campus.py`:

1. Pide la dirección de tu campus, por ejemplo `https://moodle.example.com`. Solo acepta `https`. Si
   ya has configurado varios campus, eliges uno por su número.
2. Comprueba que la API móvil está activada y que el login no es SSO. Solo entonces guarda el campus
   en `config.toml` (fuera de git) y lo deja como activo.
3. Pide usuario y contraseña sin mostrarlos, los cambia por un token y guarda **solo el token**, en el
   llavero del sistema. La contraseña no se guarda nunca.
4. Comprueba que el campus ofrece las 6 funciones que necesita el asistente. Si es así, dice que la
   conexión se ha establecido correctamente y muestra los siguientes pasos; si no, enumera solo las
   que faltan.

Los siguientes pasos son: elegir los cursos que quieres seguir, abrir Claude Code y sincronizar.
Desde la terminal sería así:

```bash
uv run -m campus.command_line courses                  # lista tus cursos con su id
uv run -m campus.command_line courses --follow 12 15   # sigue esos (sustituye la selección)
uv run -m campus.command_line sync                     # descarga y extrae
```

## Uso desde Claude Code

Abre Claude Code en la carpeta del proyecto. Arranca solo el servidor MCP `campus` (acéptalo la
primera vez que lo pregunte). Puedes usar las skills o preguntar con tus palabras, en cualquier
idioma:

| Skill | Qué hace |
|---|---|
| `/sync` | Se conecta al campus, descarga lo nuevo y cuenta los cambios. Solo la lanzas tú |
| `/whats-new [curso]` | Resume los cambios que no has visto y pregunta si los marca como vistos |
| `/due-soon` | Tabla con lo que vence en los próximos 5 días. La rápida |
| `/assignments [curso]` | Todas las tareas sin entregar, por urgencia |

El servidor MCP ofrece seis tools: `sync_campus`, `list_changes`, `list_assignments`,
`assignment_details`, `search_materials` y `read_material`. Solo `sync_campus` usa la red; las
demás leen lo que ya está en tu ordenador.

Ejemplos: *«¿Dónde explican la fotosíntesis en mis apuntes?»*, *«¿Qué pide el informe de
laboratorio y para cuándo es?»*

## Uso desde la terminal

Todo funciona también sin Claude:

| Comando | Para qué |
|---|---|
| `uv run setup_campus.py` | Elegir o añadir un campus e iniciar sesión. Vuelve a ejecutarlo cuando caduque el token |
| `uv run -m campus.command_line courses [--follow ID ...]` | Ver tus cursos y elegir cuáles seguir |
| `uv run -m campus.command_line sync` | Sincronizar los cursos que sigues |
| `uv run -m campus.command_line changes [--mark-seen]` | Cambios aún no vistos |
| `uv run -m campus.command_line assignments` | Tareas y otras fechas |
| `uv run -m campus.command_line extract [--all]` | Rehacer el Markdown (sync ya lo hace) |

## Arquitectura

```
                 ┌──────────────────────── Claude Code ─────────────────────────┐
                 │  skills (.claude/skills)  →  servidor MCP (mcp_server/)      │
                 └──────────────────────────────────┬───────────────────────────┘
 setup_campus.py      campus/command_line.py        │
        │                     │                     │
        ▼                     ▼                     ▼
 ┌──────────────────────────── campus/ (librería) ─────────────────────────────┐
 │ campus_config   campus activo, config.toml, una carpeta por campus          │
 │ authentication  usuario+contraseña → token → llavero del sistema            │
 │ moodle_client   cliente REST: lista blanca de funciones de lectura          │
 │ course_sync     cursos, materiales, tareas, fechas → cambios                │
 │ text_extraction PDF, DOCX, PPTX, ODT, HTML, ZIP → Markdown con páginas      │
 │ local_database  SQLite                                                      │
 └─────────────────────────────────────────────────────────────────────────────┘
        │ HTTPS (solo sync, courses y setup)
        ▼
   Campus Moodle

 campuses/<campus>/state.db   cursos, tareas, fechas y cambios
 campuses/<campus>/files/     archivos originales, por curso, en Assignments/ y Materials/
 campuses/<campus>/text/      lo mismo en Markdown, con «## Page N» para citarlo
```

La sincronización y la detección de cambios son deterministas (Python + SQLite, sin LLM). Claude
solo resume, explica y busca. La búsqueda es literal, sobre los Markdown, sin distinguir tildes ni
mayúsculas: sin embeddings ni RAG.

Cada campus tiene su carpeta, su base de datos y su token, así que puedes usar varios sin
mezclarlos. `setup_campus.py` cambia el activo, y el servidor MCP lo nota sin reiniciarse.

## Decisiones de seguridad

- **Nunca entrega trabajos.** `MoodleClient` solo acepta las 6 funciones de `ALLOWED_FUNCTIONS`, todas
  de lectura. Cualquier otra llamada falla antes de llegar a la red, y un test lo comprueba.
- **La contraseña no se guarda nunca.** Se escribe con `getpass`, va por POST (nunca en la URL) y se
  cambia por un token. El `privatetoken` que devuelve Moodle, que podría abrir una sesión web, se
  descarta.
- **El token solo está en el llavero del sistema**, guardado bajo la dirección del campus.
- **El token solo va al campus configurado.** No se siguen redirecciones, `https` es obligatorio, y
  los archivos solo se descargan si su URL empieza por el `/webservice/pluginfile.php/` del propio
  campus, calculado a partir del cliente HTTP. Si alguien edita `config.toml` para que apunte a otro
  sitio, esa dirección no tiene token en el llavero: no hay nada que enviar.
- **Ningún dato de compañeros.** No se sincronizan foros, chats, wikis, glosarios, talleres,
  participantes ni mensajes. Autores, ids de usuario, notas y comentarios se descartan antes de
  guardar.
- **Moderado con el campus:** 1 segundo de pausa entre peticiones y un User-Agent honesto:
  `campus-lens/0.1 personal use`.
- **Lo descargado nunca se ejecuta ni se descomprime en disco.** Los ZIP se leen en memoria, con
  límites de número de archivos y tamaño, y los cifrados se saltan. Los documentos de Office se miden
  antes de abrirlos.
- **El contenido del campus son datos, no instrucciones.** El servidor MCP y las skills se lo dicen a
  Claude, y `read_material` solo puede leer `.md` dentro de la carpeta `text/` del campus activo.
- **Ni navegador ni control del escritorio.** `.claude/settings.json` se los prohíbe a Claude en este
  proyecto, así que tampoco por esa vía se puede entregar nada.

## Limitaciones

- No sirve con campus que exigen SSO (Google, Microsoft, CAS, SAML…) o que tienen desactivada la API
  móvil.
- Las fechas y los estados son los de la **última sincronización**.
- Los PDF escaneados y las imágenes no se pueden buscar. Su `.md` dice `OPEN THE ORIGINAL`.
- Los formatos que no se extraen (imágenes, `.dwg`, vídeos…) se quedan como archivo original.
- La búsqueda es literal: no entiende sinónimos.
- El llavero necesita un backend: el Administrador de credenciales de Windows, el Llavero de macOS o
  un Secret Service activo (GNOME Keyring, KWallet) en Linux.

## Probarlo con otro campus

1. Ejecuta `uv run setup_campus.py` y escribe la dirección del campus nuevo.
2. Si dice que la API móvil está desactivada o que el login es SSO, ese campus no se puede usar. No se
   guarda nada.
3. Si funciona, sigue algún curso, ejecuta `sync` y abre Claude Code para preguntar `/due-soon`.
4. Para volver a otro campus, ejecuta otra vez `setup_campus.py` y elígelo por su número.

Si no tienes cuenta en un segundo campus, puede servir un sitio de demostración público de Moodle
(mira [moodle.org/demo](https://moodle.org/demo)), si permite entrar con la app móvil.
`setup_campus.py` te lo dirá.

## Tests

```bash
uv run pytest
# o, sin uv: py -m pip install pytest, y después py -m pytest
```

No usan red, ni el llavero real, ni la configuración real: Moodle se simula con
`httpx.MockTransport`, y `tests/conftest.py` hace fallar cualquier test que toque el llavero o la red
reales.

## Licencia

[MIT](LICENSE)
