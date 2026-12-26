# Guía de uso

[English](USER_GUIDE.md) · **Español**

Qué puedes pedirle, qué hace cada comando y cómo funciona por dentro. Para instalarlo, mira el
[README](README.es.md).

## En un minuto

| Quiero… | Escribo |
|---|---|
| Elegir qué cursos sigo | `/courses` |
| Traer lo último del campus | `/sync` |
| Saber qué hay de nuevo | `/whats-new` |
| Ver qué vence en 5 días | `/due-soon` |
| Ver todas mis tareas | `/assignments` |
| Ver mis notas y comentarios | `/grades` |
| Saber cuántas horas más puedo faltar | `/attendance` |
| Buscar algo en los apuntes | «¿Dónde explican la división celular en los apuntes?» |
| Cambiar de campus | `uv run setup_campus.py` en una terminal |
| Actualizar campus-lens | «¿Hay una versión nueva?» |

Los comandos funcionan en cualquier chat de Claude Code abierto en la carpeta del proyecto. También
puedes preguntar con tus palabras y en tu idioma: Claude usa las mismas herramientas.

## Qué es el MCP

MCP es la forma estándar de dar herramientas a Claude. El servidor `campus` es un programa de Python
que Claude Code arranca solo. Hay tres piezas:

1. **Librería `campus/`**: habla con Moodle, guarda los datos en SQLite y pasa los materiales a texto.
2. **Servidor MCP `mcp_server/campus_server.py`**: ofrece la librería a Claude en forma de catorce tools.
3. **Skills `.claude/skills/`**: instrucciones que dicen a Claude qué tools usar y en qué orden. Son
   los comandos con `/`.

Solo `/sync` y `/courses` se conectan al campus. Lo demás lee lo que ya está en tu ordenador.

## Comandos (skills)

| Comando | Qué hace | ¿Puede lanzarlo Claude solo? |
|---|---|---|
| `/courses [lo que quieras]` | Muestra tus cursos con casillas para marcar los que sigues. En la app de escritorio, pulsa el botón y envía el mensaje que escribe. También puedes decirlo: `/courses añade biología y quita historia`. No borra nada de lo descargado | Sí |
| `/sync` | Se conecta al campus, descarga lo nuevo, lo pasa a texto y cuenta los cambios. No los marca como vistos | No |
| `/whats-new [curso]` | Lee los cambios y los materiales nuevos y los resume. Al final pregunta si los marca como vistos | Sí |
| `/due-soon` | Tabla con las tareas sin entregar de hoy a dentro de 5 días. No abre los enunciados: es la rápida | Sí |
| `/assignments [curso]` | Todas las tareas sin entregar por urgencia, con qué piden las cercanas y si las vencidas aún admiten entrega | Sí |
| `/grades [curso]` | Tus notas, de la más reciente a la más antigua, y lo que dice el profesor en los comentarios | Sí |
| `/attendance [curso]` | % de asistencia y horas de falta que te quedan. La primera vez te pide las horas totales del módulo, el % obligatorio y las horas que has faltado | Sí |

`[curso]` es opcional y vale con una parte del nombre: `/assignments biología`.

**Nunca entrega en el campus.** Eso lo haces tú.

## Añade tus propios comandos

Una skill es un archivo de texto con instrucciones, así que puedes añadir las que quieras: para hacer
apuntes, tarjetas de repaso, exámenes de práctica, un plan de estudio… Lo más fácil es pedírselo a
Claude en el chat:

> Crea en este proyecto una skill llamada `apuntes` que haga apuntes de un tema con los materiales de
> mis cursos, citando el archivo y la página.

O escríbela tú en `.claude/skills/apuntes/SKILL.md`. El nombre de la carpeta es el comando:

```markdown
---
description: Hace apuntes de un tema con los materiales del curso. Úsala cuando el usuario pida apuntes o un resumen para estudiar.
argument-hint: "<tema>"
allowed-tools: mcp__campus__search_materials mcp__campus__read_material
---

Tema: $ARGUMENTS

1. Busca el tema con `mcp__campus__search_materials`, probando varias palabras, y lee las páginas
   con `mcp__campus__read_material`.
2. Escribe los apuntes: ideas principales, definiciones, un ejemplo y cinco preguntas de repaso.
   Cita el archivo y la página de cada parte. Si algo no está en los materiales, dilo.
3. Guárdalos en la carpeta `notes` del campus activo, dentro de `campuses/`, como `<tema>.md`.
```

Después escribe `/apuntes fotosíntesis`. Si el comando no aparece, abre un chat nuevo.

- Guarda lo que creen dentro de `campuses/`: git ignora esa carpeta, así que ni tus apuntes ni los
  materiales de tus profesores se suben por error.
- No edites la carpeta `text/`: se vuelve a generar.
- Tus skills tienen los mismos límites: tampoco pueden entregar nada en el campus.

## Tools del servidor `campus`

Es lo que Claude usa por debajo. No hace falta que las escribas.

| Tool | Qué hace | ¿Usa internet? |
|---|---|---|
| `list_courses` | Tus cursos, con su id y si los sigues | **Sí** |
| `follow_courses` | Cambia qué cursos sigues (solo en tu ordenador) | No |
| `sync_campus` | Sincroniza los cursos que sigues y pasa a texto lo nuevo. No admite dos a la vez | **Sí** |
| `list_changes` | Cambios que aún no has visto. Con `mark_seen` los da por vistos | No |
| `list_assignments` | Tareas por fecha, con su id y estado, y otras fechas del campus | No |
| `assignment_details` | Fechas, estado, enunciado y adjuntos de una tarea | No |
| `search_materials` | Busca palabras en materiales y enunciados, y da archivo y página. Máximo 20 resultados, primero los materiales | No |
| `read_material` | Lee un material en texto, por trozos si es largo. Solo archivos `.md` del campus activo | No |
| `list_grades` | Tus notas por curso, con los comentarios del profesor | No |
| `attendance_status` | % de asistencia y horas que aún puedes faltar, por curso | No |
| `set_attendance` | Guarda las horas que le das para un curso (solo en tu ordenador) | No |
| `check_update` | Dice si hay una versión nueva de campus-lens y qué trae | Solo GitHub |
| `install_update` | La instala. Claude Code te pide permiso siempre | Solo GitHub |
| `skip_update` | Deja de ofrecerte esa versión, hasta la siguiente | No |

**Cómo buscar bien:** la búsqueda es literal. Todas las palabras tienen que estar en la misma página.
No distingue tildes ni mayúsculas, pero no entiende sinónimos. Si no sale nada, prueba con menos
palabras o con el término en otro idioma.

## Sincronización y espacio en disco

**¿Cada cuánto sincroniza solo?** Nunca. Solo se conecta al campus cuando escribes `/sync` (o el comando
de terminal). Hasta entonces ves los datos de la última vez.

**¿Cuánto tarda?** La primera vez, varios minutos: descarga todos los archivos uno a uno. Después solo
descarga lo nuevo. Lo que más tiempo ahorra es seguir solo los cursos de este año.

**¿Qué pasa si no hay espacio en el disco?** Siempre deja 500 MB libres. Los archivos que no caben no se
descargan, y te dice cuántos son. Las fechas, las tareas y las notas se actualizan igual, porque no ocupan
casi nada. Libera espacio y escribe `/sync` otra vez: solo descarga lo que falta.

Los archivos de más de 50 MB no se descargan nunca.

## Versiones nuevas

Al abrir un chat, nuevo o antiguo, y como mucho una vez al día, campus-lens pregunta a GitHub si hay una
versión nueva. Si la hay, Claude te dice qué trae y te deja elegir:

- **Instalarla ahora**: Claude Code pide permiso, la descarga y la instala. Puedes seguir en el mismo chat,
  y los demás que tengas abiertos también pasan a usarla. Solo si necesita librerías nuevas te dirá que
  abras un chat nuevo.
- **Ahora no**: no cambia nada. Te lo vuelve a preguntar otro día.
- **No preguntar hasta la siguiente versión**: no te vuelve a ofrecer esa. Si cambias de idea, pide a Claude
  que actualice campus-lens.

Se conservan tus cursos, lo descargado, tu configuración y tus skills. Si habías modificado los archivos
del propio proyecto, depende de cómo lo instalaste:

- **Con `git clone`**: si tus cambios chocan con la versión nueva, no instala nada y te lo dice.
- **Desde un ZIP**: se sustituyen, y los anteriores quedan en `previous_versions/<versión>.zip`.

## Varios campus

Cada campus guarda sus datos en su propia carpeta, `campuses/<campus>/`. Solo hay uno activo a la vez:

- `uv run setup_campus.py` muestra los campus que has configurado. Escribe un número para cambiar, o
  una dirección nueva para añadir otro.
- El CLI y Claude trabajan siempre con el campus activo. No hace falta reiniciar nada al cambiar.
- Cada campus tiene su token en el llavero: al cambiar no vuelve a pedir la contraseña, salvo que
  ese token haya caducado.

## Comandos de terminal

Hacen lo mismo sin Claude. Desde la carpeta del proyecto:

| Comando | Para qué |
|---|---|
| `uv run setup_campus.py` | Elegir o añadir un campus e iniciar sesión. Úsalo cuando caduque el token |
| `uv run -m campus.command_line courses` | Ver tus cursos y cuáles sigues |
| `uv run -m campus.command_line courses --follow ID ID` | Elegir los cursos que se sincronizan. Pon todos los que quieras seguir |
| `uv run -m campus.command_line sync` | Sincronizar |
| `uv run -m campus.command_line changes` | Ver los cambios (`--mark-seen` los da por vistos) |
| `uv run -m campus.command_line assignments` | Ver tareas y fechas |
| `uv run -m campus.command_line grades` | Ver tus notas y los comentarios |
| `uv run -m campus.command_line attendance` | Ver la asistencia por curso |
| `uv run -m campus.command_line attendance --course ID --hours 160 --required 80 --missed 6` | Guardar los datos de asistencia de un curso |
| `uv run -m campus.command_line functions` | Ver qué funciones de Moodle admite tu campus |
| `uv run -m campus.command_line report` | Ver qué usa tu campus, solo en recuentos: ni nombres ni notas. Sirve para proponer mejoras |
| `uv run -m campus.command_line extract --all` | Rehacer todos los textos |
| `uv run -m campus.command_line update` | Buscar una versión nueva e instalarla si aceptas |
| `uv run pytest` | Pasar los tests |

## Dónde está cada cosa

| Carpeta | Contenido | ¿En git? |
|---|---|---|
| `config.toml` | Tus campus y cuál está activo | No |
| `campuses/<campus>/files/` | Archivos originales del campus, por curso, en `Assignments` y `Materials` | No |
| `campuses/<campus>/text/` | Los mismos en Markdown, para buscar y leer | No |
| `campuses/<campus>/state.db` | Base de datos con cursos, tareas, fechas, notas, asistencia y cambios | No |
| `previous_versions/` | Archivos que sustituyó una actualización, si lo instalaste desde un ZIP | No |
| `campus/`, `mcp_server/`, `.claude/skills/`, `tests/` | El código | Sí |

Pasa a texto: PDF, DOCX, PPTX, ODT, TXT, MD, HTML, archivos de código y ZIP. Si un documento casi no
tiene texto, el `.md` dice `OPEN THE ORIGINAL`.

## Seguridad

- La contraseña no se guarda. El token está en el llavero del sistema, no en un archivo.
- El cliente de Moodle solo acepta siete funciones, todas de lectura. No hay función para entregar.
- No se sincronizan participantes, foros ni mensajes.
- El navegador y el control del escritorio están bloqueados para Claude en este proyecto.
- Hace una petición cada vez, 5 por segundo como máximo, y se identifica como
  `campus-lens/0.1 personal use`.
- Al buscar una versión nueva no envía a GitHub nada tuyo ni de tu campus.

## Limitaciones

- Las fechas y los estados son los de la **última sincronización**.
- «0 cambios» no quiere decir que todo siga igual: que entregues una tarea no cuenta como cambio.
- El estado de las tareas que vencieron hace más de 30 días solo se vuelve a consultar si siguen sin
  entregar y no han cerrado.
- Los PDF escaneados y las imágenes no se pueden buscar.
- Las notas solo aparecen cuando el profesor las publica, y solo si el curso muestra el informe de
  calificaciones.
- La asistencia se calcula con las horas que escribes tú: Moodle estándar no registra las faltas.
  El % se cuenta sobre todas las horas del módulo.

## Si algo falla

| Problema | Solución |
|---|---|
| «No campus is configured yet» | `uv run setup_campus.py` en tu terminal |
| «The token has expired» o «There is no saved token» | `uv run setup_campus.py` en tu terminal. Nunca escribas la contraseña en el chat |
| «…mobile API turned off» | Ese campus no se puede usar con esta herramienta |
| «Moodle returned an error: … [invalidlogin]» | Si en la web entras con un botón, ejecuta otra vez `uv run setup_campus.py` y elige ese botón. No insistas con la contraseña |
| «The link is…» al entrar con el navegador | Ejecuta otra vez `uv run setup_campus.py` y copia entero el enlace de la página nueva |
| «The campus says its address is…» | Escribe la dirección que indica |
| «The campus redirects to…» | Escribe la dirección que indica |
| «The campus did not return JSON» | Escribe la dirección de la portada del campus, sin `/login` ni `/my` |
| «Disk space: … files were not downloaded» o «No space left on device» | Libera espacio y escribe `/sync` otra vez |
| «No such file or directory», «WinError 3» o «WinError 206» al sincronizar en Windows | La ruta es demasiado larga. Mueve la carpeta `campus-lens` a un sitio más corto, como `C:\campus-lens` |
| «Permission denied», «WinError 5» o «WinError 32» con un archivo | Ciérralo en el otro programa y escribe `/sync` otra vez |
| «A synchronisation is already running» | Espera a que termine |
| «The campus asks to go slower» | Espera lo que te diga y escribe `/sync` otra vez: sigue por donde iba |
| «Could not connect» | Mira tu conexión y si el campus abre en el navegador |
| «Git could not update this copy» | Has modificado los archivos del propio proyecto. Pide a Claude que te ayude a conservar tus cambios, o instálalo otra vez en otra carpeta |
| «Could not save the update» | Libera espacio o cierra el archivo que indica, e instálala otra vez |
| «This chat keeps the previous version of campus-lens» | Abre un chat nuevo para usar la nueva |
| No aparece el servidor `campus` después de actualizar | Cierra todos los chats de Claude Code, ejecuta `uv sync` en la carpeta del proyecto y abre uno nuevo |
| No aparecen los comandos `/` | Abre el chat en la carpeta del proyecto |
| No aparece el servidor `campus` | Abre un chat nuevo en la carpeta del proyecto y acepta el servidor si lo pregunta |
| Falta un curso | `/courses` para seguirlo y después `/sync` |
