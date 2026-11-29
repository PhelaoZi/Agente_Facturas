---
name: sii-compras
description: >
  Baja del sitio del SII (con Claude in Chrome, sesión ya iniciada) los XML de
  las facturas de compra que faltan en la base y los carga. Usar cuando
  Christian pida "trae las compras del SII", "actualiza las compras",
  "faltan facturas de proveedores", "baja los XML del SII".
---

# Compras desde el SII

Christian deja **iniciada la sesión del SII en su Chrome**. Tú navegas con las
tools `mcp__claude-in-chrome__*` (cárgalas en UNA llamada a ToolSearch) y el
script `scripts/sii_compras.py` hace todo lo calculable. Ruta del sitio y por
qué de cada paso: `docs/sii/registro-compras.md`.

## Reglas que no se rompen

- **Solo leer y descargar.** En "Ver documentos recibidos" también se responde
  al emisor (acuse, aceptar o reclamar, Ley 19.983) y el lápiz de cada fila
  lleva ahí; en el Registro de Compras, el detalle tiene un botón **Cambiar**
  que modifica el tipo de compra. Nunca hacer clic en esos.
- **Captcha o login:** si el SII los pide, detente y pídele a Christian que lo
  resuelva. Nunca intentarlo tú.
- **Antes de descargar, confirma con Christian** el rango y cuántos archivos
  van a bajar (descargar archivos requiere su permiso en cada sesión).
- **Máximo 20 documentos por descarga.** Con más, el SII responde "Error al
  contribuyente" y la pestaña se cuelga. Por eso se baja por semana.
- **Solo tipos 33 y 34.** La guía de despacho (52) no es una compra.
- Trabaja en una pestaña nueva y ciérrala al terminar.

## Pasos

1. **Plan.** `python scripts/sii_compras.py plan` → rango pendiente (repasa los
   últimos 7 días ya cargados: es inofensivo) y URLs de lista y descarga por
   semana. Para otro rango: `--desde AAAA-MM-DD --hasta AAAA-MM-DD`.

2. **Comprobar la sesión.** `tabs_context_mcp` con `createIfEmpty`, navegar a
   la primera URL de lista. Si no aparece "ADMINISTRACIÓN DE DOCUMENTOS
   RECIBIDOS" con `Empresa: 76.308.012-9`, la sesión no está: avisa y detente.

3. **Contar por semana** (la tabla la arma JavaScript: no sirve `fetch`, hay
   que cargar la página). En cada URL de lista (tipo 33 y 34), con
   `javascript_tool`:
   ```js
   const lunes = s => { const d = new Date(s+'T12:00:00Z'); d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+6)%7)); return d.toISOString().slice(0,10); };
   const f = [...document.querySelectorAll('table tbody tr')].map(tr => [...tr.cells].map(c => c.innerText.trim())).filter(c => c.length > 6 && /\d{7,8}-/.test(c[1]));
   ({total: f.length, por_semana: f.reduce((a, c) => (a[lunes(c[5])] = (a[lunes(c[5])]||0)+1, a), {})})
   ```
   La página muestra 100 filas: si `total` es 100, revisa también `NUM_PAG=2`.
   Una semana con más de 20 → pártela en dos con `--desde/--hasta`.

4. **Confirmar con Christian** cuántas descargas son y de qué rango.

5. **Descargar** solo las semanas con documentos: `navigate` a cada URL de
   descarga del plan (con `browser_batch`, una espera de 3 s entre cada una).
   "ended without loading a page" es lo normal: significa que bajó el archivo.

6. **Mover y revisar sin escribir en la BD.**
   `python scripts/sii_compras.py mover --minutos 60` y luego
   `python scripts/sii_compras.py revisar`. Compara los documentos con el conteo
   del paso 3. Si hay **proveedores sin clasificar**, deduce por los ítems si
   son insumo o gasto, agrégalos a `PROVEEDORES_INSUMOS` / `PROVEEDORES_GASTOS`
   en `scripts/sync_compras.py` con un comentario de qué venden, y cuéntale a
   Christian cómo los clasificaste.

7. **Cargar.** `python scripts/sync_compras.py`. "Sin ítems reconocidos" con
   un "Sin cambio" justo arriba no es un error: había un precio más nuevo.

8. **Reportar** en términos de negocio: documentos cargados, gastos nuevos,
   insumos que cambiaron de precio (con %, y revisa los saltos de más de 30%:
   suele ser otro formato de envase o de proveedor), y proveedores nuevos.
   `python scripts/costo_sku.py` muestra los costos por cerveza ya actualizados.

9. **Commitear** `scripts/sync_compras.py` (si cambió) y
   `facturas-compras/.procesados.json`. Los XML no van a git. Antes de
   commitear, `git branch --show-current`: otro agente puede haber cambiado
   de rama.
