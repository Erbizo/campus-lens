# Guía de uso

[English](USER_GUIDE.md) · **Español**

Qué puedes pedirle, qué hace cada comando y cómo funciona por dentro. Para instalarlo, mira el
[README](README.es.md).

## En un minuto

| Quiero… | Escribo |
|---|---|
| Traer lo último del campus | `/sync` |
| Saber qué hay de nuevo | `/whats-new` |
| Ver qué vence en 5 días | `/due-soon` |
| Ver todas mis tareas | `/assignments` |
| Buscar algo en los apuntes | «¿Dónde explican la división celular en los apuntes?» |
| Cambiar de campus | `uv run setup_campus.py` en una terminal |

Los comandos funcionan en cualquier chat de Claude Code abierto en la carpeta del proyecto. También
puedes preguntar con tus palabras y en tu idioma: Claude usa las mismas herramientas.

## Qué es el MCP

MCP es la forma estándar de dar herramientas a Claude. El servidor `campus` es un programa de Python
que Claude Code arranca solo. Hay tres piezas:

1. **Librería `campus/`**: habla con Moodle, guarda los datos en SQLite y pasa los materiales a texto.
2. **Servidor MCP `mcp_server/campus_server.py`**: ofrece la librería a Claude en forma de seis tools.
3. **Skills `.claude/skills/`**: instrucciones que dicen a Claude qué tools usar y en qué orden. Son
   los comandos con `/`.

Solo `/sync` se conecta al campus. Lo demás lee lo que ya está en tu ordenador.

## Comandos (skills)

| Comando | Qué hace | ¿Puede lanzarlo Claude solo? |
|---|---|---|
| `/sync` | Se conecta al campus, descarga lo nuevo, lo pasa a texto y cuenta los cambios. No los marca como vistos | No |
| `/whats-new [curso]` | Lee los cambios y los materiales nuevos y los resume. Al final pregunta si los marca como vistos | Sí |
| `/due-soon` | Tabla con las tareas sin entregar de hoy a dentro de 5 días. No abre los enunciados: es la rápida | Sí |
| `/assignments [curso]` | Todas las tareas sin entregar por urgencia, con qué piden las cercanas y si las vencidas aún admiten entrega | Sí |

`[curso]` es opcional y vale con una parte del nombre: `/assignments biología`.

**Nunca entrega en el campus.** Eso lo haces tú.

## Tools del servidor `campus`

Es lo que Claude usa por debajo. No hace falta que las escribas.

| Tool | Qué hace | ¿Usa internet? |
|---|---|---|
| `sync_campus` | Sincroniza los cursos que sigues y pasa a texto lo nuevo. No admite dos a la vez | **Sí** |
| `list_changes` | Cambios que aún no has visto. Con `mark_seen` los da por vistos | No |
| `list_assignments` | Tareas por fecha, con su id y estado, y otras fechas del campus | No |
| `assignment_details` | Fechas, estado, enunciado y adjuntos de una tarea | No |
| `search_materials` | Busca palabras en materiales y enunciados, y da archivo y página. Máximo 20 resultados, primero los materiales | No |
| `read_material` | Lee un material en texto, por trozos si es largo. Solo archivos `.md` del campus activo | No |

**Cómo buscar bien:** la búsqueda es literal. Todas las palabras tienen que estar en la misma página.
No distingue tildes ni mayúsculas, pero no entiende sinónimos. Si no sale nada, prueba con menos
palabras o con el término en otro idioma.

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
| `uv run -m campus.command_line extract --all` | Rehacer todos los textos |
| `uv run pytest` | Pasar los tests |

## Dónde está cada cosa

| Carpeta | Contenido | ¿En git? |
|---|---|---|
| `config.toml` | Tus campus y cuál está activo | No |
| `campuses/<campus>/files/` | Archivos originales del campus, por curso, en `Assignments` y `Materials` | No |
| `campuses/<campus>/text/` | Los mismos en Markdown, para buscar y leer | No |
| `campuses/<campus>/state.db` | Base de datos con cursos, tareas, fechas y cambios | No |
| `campus/`, `mcp_server/`, `.claude/skills/`, `tests/` | El código | Sí |

Pasa a texto: PDF, DOCX, PPTX, ODT, TXT, MD, HTML, archivos de código y ZIP. Si un documento casi no
tiene texto, el `.md` dice `OPEN THE ORIGINAL`.

## Seguridad

- La contraseña no se guarda. El token está en el llavero del sistema, no en un archivo.
- El cliente de Moodle solo acepta seis funciones, todas de lectura. No hay función para entregar.
- No se sincronizan participantes, foros ni mensajes.
- El navegador y el control del escritorio están bloqueados para Claude en este proyecto.
- Espera 1 segundo entre peticiones y se identifica como `campus-lens/0.1 personal use`.

## Limitaciones

- Las fechas y los estados son los de la **última sincronización**.
- «0 cambios» no quiere decir que todo siga igual: que entregues una tarea no cuenta como cambio.
- El estado de las tareas que vencieron hace más de 30 días solo se vuelve a consultar si siguen sin
  entregar y no han cerrado.
- Los PDF escaneados y las imágenes no se pueden buscar.

## Si algo falla

| Problema | Solución |
|---|---|
| «No campus is configured yet» | `uv run setup_campus.py` en tu terminal |
| «The token has expired» o «There is no saved token» | `uv run setup_campus.py` en tu terminal. Nunca escribas la contraseña en el chat |
| «…mobile API turned off» o «…that is SSO» | Ese campus no se puede usar con esta herramienta |
| «The campus redirects to…» | Escribe la dirección que indica |
| «A synchronisation is already running» | Espera a que termine |
| «Could not connect» | Mira tu conexión y si el campus abre en el navegador |
| No aparecen los comandos `/` | Abre el chat en la carpeta del proyecto |
| No aparece el servidor `campus` | Abre un chat nuevo en la carpeta del proyecto y acepta el servidor si lo pregunta |
| Falta un curso | `uv run -m campus.command_line courses --follow …` con los id de todos, y después `/sync` |
