# SII — Cómo leer el Registro de Compras (RCV)

> Esto ya está automatizado en la skill **`/sii-compras`** (`.claude/skills/sii-compras/`),
> con el script `scripts/sii_compras.py`. Estas notas son el porqué de cada paso.

Notas de la primera navegación (2026-11-29, con Claude in Chrome sobre la
sesión ya iniciada de Christian). Base para una futura skill de extracción.

## Ruta

1. **Registro de Compras y Ventas:** `https://www4.sii.cl/consdcvinternetui/`
   (requiere sesión iniciada en sii.cl; la sesión es la del RUT personal).
2. **Selector RUT:** trae la persona y la empresa. Elegir **76308012-9**
   (Elaboradora y Comercializadora Vintage SPA). Período: mes + año → *Consultar*.
3. Pestaña **COMPRA → Registro**: resumen por tipo de documento. Cada tipo
   (`Factura Electrónica (33)`, `Factura no Afecta o Exenta Electrónica (34)`)
   es un link al detalle.
4. **Detalle:** tabla paginada (10 por página, ordenada por fecha desc.) con
   RUT proveedor, folio, fecha docto., fecha recepción, acuse, exento, neto,
   IVA, otros impuestos y total. **No trae la razón social** del proveedor.

## Llamadas internas (para automatizar sin clicks)

La página es una SPA que pide los datos por POST JSON:

- `https://www4.sii.cl/consdcvinternetui/services/data/facadeService/getResumen`
- `https://www4.sii.cl/consdcvinternetui/services/data/facadeService/getDetalleCompra`

Falta capturar el cuerpo de la petición (formato del período y del RUT) para
llamarlas directo con la sesión del navegador.

## Razón social del proveedor

Cada fila abre `https://www4.sii.cl/complementoscvui/#/detalleDocumento/<rut_empresa>/<dv>/<rut_prov>/<dv>/COMPRA/<tipo>/<folio>/<AAAAMM>`.
La razón social está en un `<input>`, no en el texto de la página.

**⚠ Esa página es para MODIFICAR el tipo de compra** (botón *Cambiar*, que
altera el registro tributario). Solo leer: nunca hacer clic en *Cambiar*.

Alternativa más rápida: el botón **Exportar Csv** del detalle trae todo, con
razón social, en un archivo (es una descarga: pedir permiso).

## Lo que el RCV NO tiene

Solo cabeceras: sin líneas de detalle. Para actualizar precios de insumos
(`maestro_insumos`) hacen falta los **XML** de las facturas recibidas, que se
bajan por otro servicio del SII. El RCV sirve para saber **qué falta cargar**,
no para cargarlo.

## Descargar los XML de compras (documentos recibidos)

Es de donde salen los `DTE_DOWN76308012…xml` de `facturas-compras/`.

1. `https://www.sii.cl/servicios_online/1039-1183.html` (Sistema de facturación
   gratuito) → *Historial de DTE y respuesta a documentos recibidos* →
   **Ver documentos recibidos - Generar respuesta al emisor**.
2. Llega a `https://www1.sii.cl/cgi-bin/Portal001/mipeAdminDocsRcp.cgi`, ya en la
   empresa 76.308.012-9. Esta lista **sí trae la razón social**.
3. *SELECCIÓN DE DOCUMENTOS*: filtros `FEC_DESDE`, `FEC_HASTA` (AAAA-MM-DD),
   `TPO_DOC`, `RUT_EMI`, `ESTADO`. Los filtros viajan en la URL, así que una
   búsqueda se puede abrir directo:
   `mipeAdminDocsRcp.cgi?NUM_PAG=1&FEC_DESDE=2026-07-24&FEC_HASTA=2026-11-29&TPO_DOC=33`
   (100 documentos por página).
4. Botón **Archivo Respaldo** (`new_win_down('XML')`): descarga UN XML con todos
   los documentos filtrados. La skill descarga los XML directamente cuando la ejecutas.

**⚠ En esta misma página se responde al emisor** (acuse de recibo, aceptar o
reclamar la factura, Ley 19.983): el lápiz de cada fila lleva ahí. Esas
respuestas tienen efecto tributario y comercial. Solo leer y descargar.

**⚠ Guías de despacho (tipo 52):** `sync_compras.py` no filtra por tipo. Si un
proveedor manda guía y después factura por la misma compra, el gasto se cuenta
dos veces. Descargar por tipo (`TPO_DOC=33` y `TPO_DOC=34`), no "Todos".

Entre el 24-jul y el 29-nov de 2026 hay 129 recibidos: 100 facturas (33), 15
exentas (34) y 14 guías (52).

El campo oculto `recaptcha-response` indica que el SII puede pedir un captcha:
si aparece, lo resuelve Christian, no el agente.

## Lo encontrado el 2026-11-29

Últimas 10 facturas de compra (tipo 33) de noviembre: ninguna está en
`gastos_operativos`. La última compra cargada en la base es del **2026-07-23**
(y el último precio de insumo, también). Faltan ~4 meses de compras.

Proveedores identificados: Comercial Mundo Cervecero (76045387-0), Almacén
Cervecero (76448126-7), Comercial CL (76120331-2, combustible), Bucarest
(77755083-7), Autopista Vespucio Norte (76166816-1), Distribuidora Río Serrano
(76199121-3), Bonta Publicidad (76989164-1). Exentas (34): autopistas y peajes.
