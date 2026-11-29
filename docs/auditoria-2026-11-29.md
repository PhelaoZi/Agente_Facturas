# Auditoría Zigurat ERP — 29 de noviembre de 2026

Auditoría hecha tras ~3 meses sin desarrollo activo (último commit: 27-sep).
Revisa el estado real del sistema en producción, la deuda de diseño, y qué
novedades de Claude / Claude Code (sep–nov 2026) sirven para acelerar.

---

## 1. Resumen en tres líneas

1. **El teléfono lleva 80 días congelado.** La nube (InsForge) no responde desde
   el 10-sep; la app móvil muestra los datos del 9-sep.
2. **El dinero por cerveza no se calcula desde el 16-ago.** 90 facturas
   (16 de agosto + 74 de sep–nov) están fuera del ranking de cervezas, del
   panel de productos y del chat. Incluye la **Witbier nueva** (18-nov), que el
   sistema todavía no reconoce.
3. **El resto está sano:** 703 tests en verde, backup y brief diarios corriendo
   sin falla, GitHub al día. El problema no es el código: son **fallas
   "no fatales" que nadie ve**. La mejora de mayor retorno es que el sistema
   avise cuando algo se queda atrás.

---

## 2. Hallazgos críticos (producción)

### C1. La nube está caída desde el 10 de septiembre

| Evidencia | Valor |
|---|---|
| Último sync OK | 2026-09-09 08:15 (`logs/sync_nube.log`) |
| Errores desde entonces | 1 diario, `SSL connection has been closed unexpectedly` |
| API HTTP del proyecto | **HTTP 503 — "No backend services available for app"** |
| Tarea programada "Zigurat - Sync Nube" | `LastTaskResult = 1` (falla) |

El servidor acepta la conexión y la corta: el backend del proyecto
`zigurat-movil` está detenido del lado de InsForge (pausado por inactividad,
plan/facturación o migración de la plataforma). **No es un bug del código** —
probé con y sin `sslmode` y falla igual.

**Por qué nadie lo notó:** `sync_nube.py` registra el error como
*"no fatal para el pipeline"* (correcto: no debe frenar la importación), pero ese
log no lo lee nadie. 82 errores acumulados.

**Acción (tuya):** entrar al panel de InsForge y ver el estado del proyecto. Si
fue pausado, reactivarlo; si cambió la URL de la BD, actualizar
`INSFORGE_DB_URL` en `.env`. Después correr `python scripts/sync_nube.py` una
vez — sube todo, porque trunca y recarga.

### C2. La atribución de ingreso por cerveza está 3,5 meses atrasada

| Mes | Facturas | Con atribución | Con evidencia (`dte_lineas`) |
|---|---:|---:|---:|
| 2026-07 | 35 | 35 | 16 |
| 2026-08 | 29 | **13** | 29 |
| 2026-09 | 14 | **0** | 14 |
| 2026-10 | 26 | **0** | 26 |
| 2026-11 | 34 | **0** | 34 |

**Causa:** las facturas de sep–nov se importaron por consola
(`parse_dte → validate_changes → sync_db`; el `changes.json` y el
`dte-archivo/` del 28-nov lo confirman). **Ese camino no encadena la
atribución**: solo el botón "Importar DTE" del dashboard la corre
(`_tareas_post_importacion`). El arreglo del 16-ago tapó un camino de dos.

La evidencia sí se guardó bien (todas tienen `dte_lineas`), así que **no se
perdió nada**: basta recalcular. Simulación de hoy (`--simular`, no escribe):

```
Documentos:   968 de 980 atribuidos     Atribuido: $101.001.118 (95,8%)
Cuadratura:   OK (diferencia $0)
Sin atribuir: linea_desconocida 8 docs $2.342.154  ← sube por los nombres nuevos
```

Nombres que el clasificador no reconoce:

| Línea | Desde | Qué es (a confirmar) |
|---|---|---|
| `Barril 30L Witbier` (6 u.) + `Logistica Witbier` | 18-nov | **Cerveza nueva** → agregar a `CERVEZAS` |
| `Barril 30L Witbear` (1 u.) | 19-nov | Errata de Witbier |
| `Servicio de Maquila` (1.020 u.) | 14-sep | **Línea de negocio nueva** (maquila a terceros). No es cerveza propia: clasificar como servicio |

Ojo también: la Witbier no tiene receta ni costo cargado, así que el margen de
esa cerveza no existe todavía.

**Acción:** (1) agregar Witbier/Witbear a `CERVEZAS` y Maquila como servicio en
`app/negocio/clasificacion_lineas.py`; (2) correr
`python scripts/calcular_atribucion.py`; (3) **mover el encadenado al pipeline**
para que no dependa de por dónde entró la factura (ver M1).

### C3. Trabajo sin commitear y wiki congelada

- 57 briefs diarios (27-sep → 29-nov) sin commitear. El protocolo de
  `AGENTS.md` pide commitear siempre; la tarea programada escribe sola y nunca
  commitea.
- `wiki/` y `raw/` (perfiles de cliente) se actualizaron por última vez el
  16-ago: también se actualizan solo desde el dashboard.
- Trabajó un **tercer agente** (Codex, carpeta `.codex/`) que no figura en
  `AGENTS.md`. Su `config.toml` tiene la clave de la BD en texto plano: está en
  `.gitignore`, pero **OneDrive sí lo sube a la nube de Microsoft** (igual que
  `.env`).

---

## 3. Deuda de diseño (no urgente)

| # | Hallazgo | Por qué importa | Propuesta |
|---|---|---|---|
| D1 | `@modelcontextprotocol/server-postgres` | El proyecto MCP lo archivó: ya no recibe mantenimiento ni parches. Además lleva la conexión con clave en `args` de `.mcp.json` | Reemplazar por un servidor Postgres mantenido, o exponer una tool propia de solo lectura (ya existe la lógica en `ejecutar_sql_local`) |
| D2 | 241 permisos sueltos en `settings.local.json` | Muchos son comandos de un solo uso (rutas de XML de abril). Ruido y superficie | Limpiar; con *auto mode* (ahora default) la mayoría sobra |
| D3 | 16 skills, 9 nunca probadas; el menú excede su presupuesto y trunca entradas | Una skill truncada no se activa y no avisa | `/skill-doctor` para medir; `claude plugin eval` para probarlas |
| D4 | Modelo del chat del teléfono: `gemini-2.5-flash` ($0,30/$2,50 por MTok) | Hoy existe **Claude Haiku 5.5 a $0,10/$0,50** — 3 a 5 veces más barato — y `functions/_shared/chat_loop.ts` ya tiene el camino directo a Anthropic | Comparar con un set de evaluación (M2) antes de cambiar; no por fe |
| D5 | El selector del chat local ofrece `anthropic/claude-sonnet-5` | Ya hay Sonnet 5.5 ($2/$10) y Haiku 5.5 | Actualizar la whitelist tras medir |
| D6 | `dashboard.py` (1.501 líneas) y `wiki_update.py` (1.198) | Archivos grandes son los que más se rompen cuando dos agentes los tocan | Partir por funcionalidad cuando toque modificarlos, no antes |

---

## 4. Novedades de Claude y Claude Code (sep–nov 2026) — qué sirve aquí

### Modelos nuevos (API)

| Modelo | ID | Lanzado | $/MTok entrada / salida | Uso sugerido aquí |
|---|---|---|---|---|
| Haiku 5.5 | `claude-haiku-5-5` | 7-oct | 0,10 / 0,50 | **Chat del teléfono y del PC**: consultas con tools, muy barato |
| Sonnet 5.5 | `claude-sonnet-5-5` | 28-sep | 2 / 10 | Chat cuando la pregunta es analítica |
| Opus 5.5 | `claude-opus-5-5` | 22-sep | 4 / 20 | Claude Code (este) |
| Fable 5.2 | `claude-fable-5-2` | 9-nov | 8 / 40 | Diseño/auditorías largas; caro para el día a día |

Todos con 1M de contexto. Retiros: Sonnet 4.5 el 30-nov (no lo usas).

### Claude Code

| Novedad | Qué hace | Cómo aplica |
|---|---|---|
| **Auto mode por defecto** | Un clasificador aprueba lo seguro y frena lo riesgoso; las sesiones nuevas arrancan así | Reemplaza la lista de 241 permisos (D2). Nota: `defaultMode: "bypassPermissions"` en settings de proyecto ya no tiene efecto |
| **`/skill-doctor`** (v2.1.252) | Muestra cuánto contexto gasta y cuánto se usa cada skill | Resolver D3 en minutos |
| **`claude plugin eval`** (v2.1.269) | Arma y corre pruebas de skills/plugins | Probar las 9 skills nunca ejecutadas |
| **Hooks nuevos**: `PermissionDenied`, `PreSkillShellCommand`, `"onFailure": "block"` en hooks `mcp_tool` | Más puntos de control | Un hook que bloquee si el MCP de postgres recibe algo que no sea SELECT (doble cinturón) |
| **`/code-review` con severidad** | Revisa el diff y clasifica bugs | Antes de mergear cambios al pipeline DTE |
| **`/tasks`** y tareas programadas en la nube (`/schedule`) | Lista y crea tareas recurrentes | **Las de la nube NO sirven para tus jobs**: no alcanzan tu Postgres local. Mantener el Programador de tareas de Windows |
| **`claude mcp add-json <n> -`** (v2.1.327) | Registra un MCP leyendo el JSON por stdin | Sacar la clave de `.mcp.json` (D1) |
| **Navegador integrado** de la app de escritorio | Claude abre y prueba el dashboard en localhost | Verificar cambios del dashboard sin que tú hagas clic |
| **MCP tasks en segundo plano** (v2.1.319) | Tools largas no bloquean la sesión | Útil si un día una consulta pesada corre por MCP |

### API (para el chat del teléfono)

- **Diagnóstico de caché** (GA 23-sep) y caché más barata en Sonnet 5.5: el
  system prompt del chat es largo y fijo → cachearlo baja el costo por pregunta.
- **Compactación bajo demanda** (beta): resúmenes de conversación largas sin
  armarlos a mano.
- **Usage and Cost Analytics API** (beta): costo real por día sin depender de la
  tabla `chat_uso`.
- *Managed Agents*, *message threads*, *Claude Tag*: no aportan a este proyecto
  hoy. Más piezas, mismo resultado.

### Tendencia de la industria que sí importa

**Evals antes que modelos.** El patrón que se impuso este año: un set fijo de
preguntas con respuesta conocida, corrido en cada cambio de modelo o de prompt.
Ya tienes los casos — los escribiste tú en `CLAUDE.md` ($113.013.363 histórico,
A&C primero en Cream Ale 2026, etc.). Falta convertirlos en un test.

---

## 5. Mejoras propuestas, en orden

### M1. Encadenar lo derivado dentro del pipeline, no del dashboard

Que `sync_db.sincronizar_en_cursor` (el punto por donde pasan **ambos** caminos)
deje marcada una "atribución pendiente", y que el brief diario la recalcule si
está pendiente. Así da igual si la factura entró por la web, la consola,
Claude Code, Antigravity o Codex.
*Por qué ahí y no en un hook de Claude Code:* un hook solo protege las sesiones
de Claude Code; Codex y Antigravity no lo ejecutan.

### M2. Semáforo de salud en el brief diario

Una sección al inicio del brief que ya lees cada mañana:

```
## Salud del sistema
- ✅ Backup BD: anoche 22:00
- ❌ Nube: sin sync desde 2026-09-09 (80 días)
- ❌ Atribución: 90 facturas sin calcular
- ⚠ Nombres nuevos sin clasificar: Witbier, Servicio de Maquila
- ⚠ 57 archivos sin commitear
```

Costo: una función de ~30 líneas en `app/briefing/data.py` y su test. Habría
detectado C1 y C2 al día siguiente. **Es la mejora con mejor relación
costo/beneficio de esta auditoría.**

### M3. Set de evaluación del chat

`tests/test_eval_chat.py` (marcado para correr a mano, gasta tokens): 15–20
preguntas de negocio con la cifra correcta, corridas contra cada modelo de la
whitelist. Con eso decidir D4/D5 con datos: precio por pregunta y aciertos.

### M4. Limpieza de configuración de Claude Code

Podar `settings.local.json`, correr `/skill-doctor`, decidir qué skills se
borran, sacar la clave de `.mcp.json`, agregar Codex a `AGENTS.md`.

### M5. Roadmap de negocio pendiente (ya estaba escrito)

Conciliar pagos del banco desde el chat y desmarcar un pago, con el mismo
mecanismo propose/confirm/execute. Cargar receta y costo de la Witbier.
Definir cómo se registra la maquila (¿ingreso aparte en los reportes?).

---

## 6. Qué necesito de ti

1. **Revisar el proyecto `zigurat-movil` en el panel de InsForge** (no tengo
   acceso a tu cuenta). Decirme qué estado muestra.
2. **Confirmar:** ¿Witbier es una cerveza nueva y "Witbear" su errata? ¿La
   maquila del 14-sep fue un servicio puntual o una línea que va a seguir?
3. **Briefs:** ¿se commitean (historial) o se sacan de git (`.gitignore`)? Hoy
   están a medio camino.
4. Visto bueno para partir por **C2 + M1 + M2**, que puedo hacer sin tu
   intervención.

---

*Fuentes de las novedades:* [changelog de Claude Code](https://code.claude.com/docs/en/changelog),
[What's new de Claude Code](https://code.claude.com/docs/en/whats-new),
[release notes de la API](https://platform.claude.com/docs/en/release-notes/overview),
[modelos](https://platform.claude.com/docs/en/about-claude/models/overview),
[precios](https://platform.claude.com/docs/en/about-claude/pricing).
