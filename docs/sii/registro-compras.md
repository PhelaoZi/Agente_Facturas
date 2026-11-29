# SII — Cómo leer el Registro de Compras (RCV)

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

## Lo encontrado el 2026-11-29

Últimas 10 facturas de compra (tipo 33) de noviembre: ninguna está en
`gastos_operativos`. La última compra cargada en la base es del **2026-07-23**
(y el último precio de insumo, también). Faltan ~4 meses de compras.

Proveedores identificados: Comercial Mundo Cervecero (76045387-0), Almacén
Cervecero (76448126-7), Comercial CL (76120331-2, combustible), Bucarest
(77755083-7), Autopista Vespucio Norte (76166816-1), Distribuidora Río Serrano
(76199121-3), Bonta Publicidad (76989164-1). Exentas (34): autopistas y peajes.
