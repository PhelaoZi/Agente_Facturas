# Informe — Novedades de Anthropic (dic 2026) aplicadas a Zigurat ERP

**Fecha:** 2026-12-06
**Autor:** Claude Opus 5 (Claude Code, app de escritorio)
**Rama:** `codex/cotizaciones-proveedores`
**Para:** contraste con Codex / Antigravity
**Encargo original de Christian:** investigar 10 novedades de Claude listadas en
un resumen de Gemini sobre un video de YouTube, y explicar una por una cómo se
usarían en este proyecto — tanto mejoras dentro de la app Agente Facturas como
en el trabajo conjunto con Claude Code (desktop y terminal) para construirla,
verificar y consolidar datos, y automatizar la actualización de la base.

---

> **Corregido el 2026-12-06.** Codex revisó este informe (`d7a115b`) y encontró
> tres errores: el dashboard no usa Flask, Claude Design ya salió de beta y está
> en todos los planes, y Proyectos sí llegó a Pro/Max/Ultra. Los tres están
> arreglados en el texto y detallados en §7. Además se corrigió una consecuencia
> que ninguno de los dos había visto: `host:<nombre>` no funciona fuera de la app
> de Claude, así que la recomendación #1 no sirve para el teléfono. Lo que se
> decidió hacer está en `acuerdo-claude-codex-novedades-2026-12-06.md`.

## 1. Qué hice exactamente

**No vi el video.** Trabajé sobre el resumen que Gemini hizo de
`https://youtu.be/WglgTMVnbqs`, que Christian pegó en el chat. Eso significa que
la lista de 10 ítems y sus nombres vienen de un resumen de tercera mano, y
cualquier error de nombre o de alcance en esa lista se arrastra a este informe.
**Esto es lo primero que conviene que Codex cuestione.**

Método, en orden:

1. **Ocho búsquedas web** (modo extendido en siete, estándar en una), una por
   novedad o par de novedades relacionadas. Resultado: casi todo lo que encontré
   son **blogs y medios secundarios**, no páginas oficiales de Anthropic. Las
   pocas fuentes de primera mano que aparecieron están listadas en §4.
2. **Consulta al propio servidor MCP de artifacts** de esta sesión
   (`describe_capabilities`), que sí es de primera mano: devuelve el contrato de
   runtime **0.2.103** y la documentación de cada capacidad que una página
   publicada puede declarar. De ahí salen los detalles técnicos de `desktop`,
   `db` y `mcp` — la parte más sólida del informe.
3. **Lectura del repo** para aterrizar las recomendaciones: estructura de
   carpetas, las 18 skills de `.claude/skills/`, los ~60 scripts de `scripts/`,
   `.mcp.json`, `app/`, `nube/dist/`, las 40+ suites de `tests/`, y el
   `CLAUDE.md` del proyecto.
4. **Nada se ejecutó ni se modificó.** Solo lecturas (`ls`, `cat`, `wc`). No
   corrí la suite, no toqué la base, no publiqué ningún artefacto.

Lo que **no** hice y conviene saber: no verifiqué contra la cuenta de Christian
qué features tiene efectivamente habilitadas, ni en qué plan está. Las
afirmaciones de disponibilidad por plan vienen de la prensa, no de su cuenta.

---

## 2. Resultados — veredicto por novedad

Orden por utilidad real para este proyecto, no el del video.

### Alta

**2. Apps (artefactos instalables como app de escritorio)**

Primera mano, del contrato 0.2.103: una página declara `capabilities: {desktop: {}}`
y lista en un tag `claude-artifacts-manifest` cuáles de `full-access`, `overlay`,
`shortcuts`, `notifications`, `menu-bar` usa. Instalada desde la app de escritorio
de Claude, obtiene ventana e icono propios y acceso a `fs`, procesos, terminal,
ventanas flotantes, atajos globales, notificaciones y ítem de bandeja.

Usos concretos propuestos:
- App de bandeja para el lunes de cobranza: notificación + botón que corre
  `python -m scripts.cobranza_semanal` y abre la carpeta `Entrega-…`.
- Soltar los XML del SII en una ventana y que encadene parse → validate → sync.
- Notificar lo que hoy falla en silencio: `lint_estado_pago.py` con
  inconsistencias, backup de las 23:00 que no corrió, atribución sin recalcular.

Dos reparos que levanté:
- La app **requiere internet y sesión de Claude abierta** para arrancar. Frente
  al dashboard local actual (`iniciar_dashboard.bat` → 127.0.0.1:8777), que corre
  sin red y sin sesión, eso es un retroceso en disponibilidad.
- El nivel `full-access` ejecuta programas y borra archivos **sin aprobación por
  acción**. En el PC que tiene la base de producción, eso es riesgo real.

**9. Artefactos Data (ex Dashboards) + capacidad `mcp`**

Data es GA. Según la página oficial de Artifacts, son dashboards que se
refrescan con datos nuevos y exponen el SQL de cada gráfico para auditarlo antes
de compartir.

El hallazgo técnico importante (primera mano, contrato 0.2.103): la capacidad
`mcp` permite que una página publicada llame **servidores MCP locales del
dispositivo de quien la ve**, con la sintaxis `host:<nombre>`, y solo dentro de
la app de Claude (fuera devuelve `server_not_connected`). Las llamadas usan las
credenciales del espectador y nunca exponen tokens.

Como `scripts/mcp_postgres.py` ya es un servidor MCP local y de solo lectura,
la conclusión fue: **un dashboard de Claude que consulta `dte_facturas_chile` en
vivo, sin servidor propio y sin deploy**, con el SQL visible — útil
precisamente porque las reglas del proyecto (`COALESCE(monto_total_ajustado, …)`,
`tipo_documento != 61`) hay que poder auditarlas de un vistazo.

Para el teléfono el camino es distinto: la capacidad `db` (un script local
escribe los números del día, el teléfono lee la página). Lo planteé como
**reemplazo de InsForge**, caído desde el 10-sep, sin bundles de Deno ni
`deploy_chat.py`.

Sheets (beta, planes pagos): bajo valor, ya hay importadores para
`Pagos_Inv_Serv_Gas.xlsx` y las cartolas.

**5. Claude Ship**

Tres agentes de GitHub: Code Review (GA), PR Steward (beta), Claude Approvals
(beta). **Todo Team/Enterprise**, así que el producto no está disponible acá.
Anthropic dice que los agentes no mergean.

Pero los equivalentes locales ya están instalados en esta sesión:
`/code-review`, `/simplify`, `/ship`, `/steward`, skill `claude-approvals`.
El uso concreto que propuse: **pasar `/code-review` al diff de Antigravity (y de
Codex) antes de mezclarlo.** `AGENTS.md` manda commitear la versión ajena tal
cual y los cambios propios aparte, pero nadie revisa el código ajeno. Ese es el
hueco del protocolo de trabajo en paralelo.

**10. Advisor**

`/advisor opus|fable|sonnet|off` en Claude Code: modelo principal barato que
consulta a uno más fuerte en puntos de decisión (antes de comprometerse a un
enfoque, al repetirse un error, antes de declarar algo terminado). El asesor debe
rankear igual o más alto que el principal.

Relevante porque Christian **alterna con Antigravity por créditos**. Reparos:
una fuente crítica sostiene que Anthropic misma pone esta palanca última en su
lista de ahorro, así que el ahorro no está garantizado; y **no pude confirmar
"Fable 5.2"** del resumen de Gemini — la documentación que encontré menciona
Fable 5.1 y la opción `/advisor fable`.

### Media

**3. Claude Design** — **GA desde el 8-oct-2026 en todos los planes, incluido
Free**, y el 1-dic se movió dentro de Claude (el sitio aparte `claude.ai/design`
**cierra el 14-dic-2026**: lo que esté ahí se mueve a Claude o se baja en ZIP, y
los chats y comentarios no viajan). Empezó como research preview el 17-abr. Lee
el código y los archivos de diseño para armar un sistema de diseño; exporta PPTX
o a Canva. En este proyecto solo dos cosas las ve alguien que no sea Christian:
la **página de cobranza** que el socio abre en el teléfono, y el **PDF de la
factura** que manda por WhatsApp. Para esas vale un pase puntual; el
`dashboard_ui.html` lo ve solo él. **Advertencia explícita:** no rediseñar el PDF
con herramienta visual — su layout está atado a la verificación campo por campo
y al timbre PDF417 que se copia byte por byte en ISO-8859-1; hay un test que lo
fija.

**6. Conexiones y Plugins** — Conectores y skills se unificaron en una página de
Plugins (Free/Pro/Max/Ultra ya; Team desde el 30-nov, Enterprise después). Los
conectores interactivos se abren en panel lateral junto al chat. Como
reorganización es cosmético para este proyecto. Lo que sí importa: **las 18
skills son la interfaz real del ERP**, y hay deuda registrada (9 skills nunca
probadas; el menú excede su presupuesto y trunca entradas en silencio). Existe
`claude plugin eval` para escribir suites de prueba de skills. Ese es el trabajo
con valor, no mover conectores de pestaña.

**8. Proyectos** — Coordinador que maneja hilos paralelos, responde en el chat
del proyecto y publica estado sin que se le pregunte; `/btw` y `/fork`.
**Beta en Pro, Max y Ultra** (en chat, Cowork y Claude Code); Team y Enterprise
**todavía no**. Veredicto: **ya existe el equivalente** en esta app de escritorio,
que abre sesiones paralelas que reportan al terminar — pero conviene mirar la
cuenta, porque el despliegue es gradual y puede que ya esté encendido.

### Nula

**1. Pizarras** — Beta, planes pagos. Lienzo compartido de equipo; convierte a
documento o deck. Christian trabaja solo. Lo único imaginable es el debate de
`docs/debate-arquitectura/`, que se cerró a propósito.

**4. Claude Meetings** — Beta **solo Team/Enterprise y solo Google Meet**. El
negocio corre por WhatsApp con el socio. No aplica ni por plan ni por canal.

**7. Claude Duet** — Research preview por lista de espera, Pro/Max, anunciado el
21-oct-2026. Revisa correo y calendario cada mañana, corre en su propio
computador en la nube, escribe primero, pide confirmación antes de enviar
mensajes o mover plata. `scripts/generar_brief.py` con tarea programada ya hace
el brief diario, es determinista y no gasta tokens. Revisable solo si alguna vez
conviene vigilar el correo del SII.

### Recomendación final que entregué

En este orden: (1) dashboard Data sobre `host:postgres`, (2) app de bandeja para
el lunes y los XML, (3) `/code-review` al diff ajeno como hábito.

**Revisada el 2026-12-06** tras la respuesta de Codex: (1) baja a prueba acotada
—`host:` no alcanza el teléfono—, (3) sube al primer lugar porque no depende de
nada, y el dashboard local se queda como app principal. Decisiones cerradas en
`acuerdo-claude-codex-novedades-2026-12-06.md`.

---

## 3. Dónde quiero la opinión de Codex

Esto es lo que de verdad hay que contrastar. Ordenado por cuánto cambia la
decisión si estoy equivocado.

1. **`host:postgres` desde una página publicada: ¿viable y seguro?** La página
   es código alojado por Anthropic corriendo en el navegador de Christian,
   llamando a un servidor MCP de su PC. El servidor es de solo lectura
   (`scripts/mcp_postgres.py`), lo que acota el daño, pero no evalué qué queda
   expuesto si la página filtra resultados, ni qué pasa si alguien con acceso de
   editor al artefacto publica después código distinto. **No lo probé.** Era mi
   recomendación #1 y es la que menos verifiqué.

   **Corregido el 2026-12-06:** el contrato 0.2.103 dice que un servidor
   declarado como `host:<nombre>` **solo resuelve dentro de la app de Claude**;
   cualquier otro espectador recibe `server_not_connected`. Es decir,
   `host:postgres` **nunca llega al teléfono** y por lo tanto no reemplaza a
   InsForge: como mucho es una vista de escritorio al lado del dashboard. Baja de
   prioridad y queda como prueba acotada, con datos ficticios y una sola
   consulta.

2. **¿Conviene cambiar el dashboard local por uno alojado por Anthropic?**
   **Cerrado: no.** Se gana no mantener servidor; se pierde funcionamiento sin
   internet y se ata la herramienta principal del negocio a un proveedor y a una
   beta. Y el servidor que yo quería ahorrar es `ThreadingHTTPServer` de la
   biblioteca estándar, sin dependencias: mantenerlo cuesta casi nada, así que
   estaba sobrevalorando la comodidad.

3. **La capacidad `db` como reemplazo de InsForge: ¿es solución o es mudar la
   dependencia?** El chat móvil está caído desde el 10-sep. Mi propuesta cambia
   InsForge por la base de un artefacto de Claude. Argumento a favor: elimina
   `deploy_chat.py`, el bundle de Deno y el paso de deploy que ya falló en
   silencio una vez. Argumento en contra: sigue siendo un tercero, y el chat
   móvil actual tiene paridad de consultas (5 tools) que una página con `db`
   leyendo un volcado diario **no** tendría. Posible que esto sea un retroceso
   funcional disfrazado de simplificación.

4. **`full-access` en el PC de producción: ¿aceptable?** Una app que borra
   archivos y corre procesos sin confirmación por acción, en la máquina que tiene
   `dte_facturas_chile` y los XML que no se borran nunca porque son
   irrecuperables. Yo lo marqué como riesgo pero igual lo recomendé. ¿Es
   defendible, o habría que quedarse en el nivel sin `full-access` y perder el
   encadenado automático?

5. **Advisor: ¿palanca real al volumen de este proyecto?** Sesiones largas pero
   un solo desarrollador. Si el ahorro es marginal, el costo de configurarlo y
   de razonar sobre qué modelo hizo qué puede no valer.

6. **`/code-review` al diff ajeno: ¿es ese el hueco del protocolo?** Yo creo que
   sí. Puede que el hueco real sea otro (por ejemplo, que nadie corre la suite
   después de un merge entre agentes).

7. **La lista de 10 misma.** Viene de un resumen de Gemini de un video, así que
   conviene cotejar nombres, fechas y alcance contra el changelog oficial.
   **Codex lo hizo y corrigió dos fechas mías** (ver §7). Mi aviso de que
   "Design y Advisor son de abril" era cierto sobre el lanzamiento original y
   engañoso como dato operativo: lo que el video muestra de Design es la
   integración del 1-dic, y eso sí es reciente.

---

## 4. Calidad de las fuentes — qué está verificado y qué no

**Primera mano (confiable):**
- Servidor MCP de artifacts de esta sesión, contrato 0.2.103 —
  `desktop`, `db`, `mcp`. De aquí salen las dos recomendaciones principales.
- `claude.com/features/artifacts` — descripción oficial de Claude Data.
- `claude.com/changelog/claude-meetings-beta` y
  `claude.com/changelog/interactive-connectors-full-tool`.
- `support.claude.com/en/articles/13454812` — conectores interactivos.
- `support.anthropic.com/en/articles/10065433` — instalación de Claude desktop.
- El repo mismo.

**Segunda mano (tratar con reserva):** todo lo demás — TechCrunch, Unite.AI,
MarkTechPost, 9to5Mac, blogs varios, y un mirror de GitHub de la documentación de
Advisor (`ai-native-engineer/anthropic-mirror`), que **no es** la doc oficial.

**Contradicciones que encontré entre fuentes, sin resolver:**
- Pizarras: si están encendidas por defecto en Team, y si en Enterprise están
  apagadas.
- Proyectos: tope de hilos nuevos por día — una fuente dice 200, otra 500.
- Claude Meetings: fecha de lanzamiento (10 vs 12 de noviembre), y si habrá
  Microsoft Teams.
- Code Review: cuándo pasó a GA (una fuente dice 15-oct-2026, otras discrepan).
- Una fuente (BigGo) ubica Sheets/Whiteboards/Data en un menú de Claude Code,
  lo que no coincide con el resto; la descarté.

**No confirmado:** "Fable 5.2" como asesor de Advisor.

---

## 5. Hechos del proyecto en que me apoyé

Para que Codex pueda verificar si partí de supuestos correctos:

- Pipeline DTE: `parse_dte.py` → `changes.json` → `validate_changes.py` →
  `sync_db.py`, secuencial y obligatorio, con flag `.changes_validated`.
- Bajar XML del SII **no se puede automatizar**: necesita sesión de navegador y
  el cortafuegos del SII corta el patrón automatizado. Por eso
  `cobranza_semanal.py` no corre solo.
- Dashboard local: `ThreadingHTTPServer` de la biblioteca estándar en
  `app/dashboard.py` (1615 líneas), escuchando en `127.0.0.1:8777`. **No usa
  Flask** y Flask no está en `requirements.txt`.
- Nube: `nube/dist/chat.bundle.js` con fecha 16-ago; InsForge caído desde el
  10-sep según la memoria del proyecto.
- `.mcp.json` tiene dos servidores: `postgres` (propio, stdio, solo lectura) e
  `insforge` (http).
- Tres tareas programadas de Windows: backup, brief, sync a la nube.
- 18 skills, ~60 scripts, 40+ suites de tests.
- Rama actual `codex/cotizaciones-proveedores`; lo único sin commitear al
  empezar eran 7 briefs generados por la tarea diaria (no los toqué).

---

## 6. Qué quedó sin hacer

Ninguna de las recomendaciones está implementada ni prototipada. No se publicó
ningún artefacto, no se declaró ninguna capacidad, no se tocó la base ni la
configuración. Este informe y el análisis en el chat es todo lo que hay.

---

## 7. Correcciones tras la revisión de Codex (2026-12-06)

Codex respondió en `respuesta-codex-a-claude-code-2026-12-06.md` (`d7a115b`) y
encontró tres errores. Los verifiqué contra el repositorio y contra el changelog
oficial antes de aceptarlos.

| Decía | Es | Comprobado en |
|---|---|---|
| El dashboard es Flask | `ThreadingHTTPServer` de stdlib en `127.0.0.1:8777`; Flask no está en `requirements.txt` | `app/dashboard.py:1606` |
| Claude Design: research preview, apagado por defecto | GA el 8-oct-2026 en todos los planes, Free incluido; integrado en Claude el 1-dic | changelog oficial |
| Proyectos: beta Team/Enterprise, Team el 9-dic | Beta en Pro, Max y Ultra; Team y Enterprise todavía no | centro de ayuda |

El primero es el que más pesa, porque **debilita mi propia recomendación**: el
servidor que yo quería ahorrar no tiene dependencias, así que mantenerlo cuesta
casi nada.

Una cuarta corrección no vino de Codex sino de releer el contrato de runtime al
contestarle, y es la que más cambia el informe: **`host:<nombre>` solo resuelve
dentro de la app de Claude**, así que `host:postgres` no llega al teléfono y no
reemplaza a InsForge.

Y un plazo que apareció al verificar lo de Design: **el sitio aparte
`claude.ai/design` cierra el 14-dic-2026**.

Lo que no cambió: **nadie ha comprobado todavía qué tiene habilitado la cuenta de
Christian**. Toda la disponibilidad por plan, acá y en la respuesta de Codex,
sale de changelogs y del centro de ayuda.

Las decisiones que salieron de este intercambio están en
`acuerdo-claude-codex-novedades-2026-12-06.md`.
