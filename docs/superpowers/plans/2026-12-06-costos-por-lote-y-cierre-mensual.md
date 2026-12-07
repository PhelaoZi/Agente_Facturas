# Control de costos por lote y cierre mensual de Zigurat

**Propuesta para revisión de Christian y Claude Code · 6 de diciembre de 2026.** Punto de partida del repositorio: `1ec70df`. El primer entregable es una ficha de lote que permita reconstruir cuánto costó la Witbier de 540 L, con respaldo para cada importe. El segundo incorpora distribución, administración y caja para explicar cuánto dejó la venta.

## Qué debería poder hacer Christian

1. Crear un lote desde una receta y confirmar qué cantidades usó y cuántos litros obtuvo.
2. Seleccionar líneas de compra o ingresar un gasto manual. Ver fecha, proveedor, cantidad, unidad, importe, tratamiento del IVA y respaldo.
3. Registrar cada jornada de envasado, incluso si parte del lote sigue en el tanque. Consultar el costo por lata o barril.
4. Al cierre del mes, revisar diésel, TAG, litros vendidos y excepciones. Ver cuánto transporte se asignó a cada cerveza.
5. Abrir una venta y seguir el cálculo desde el ingreso neto hasta el margen después del reparto. Consultar aparte gastos administrativos del mes y pagos que afectan caja.

## Qué reutilizar y qué agregar

La fuente de verdad es PostgreSQL local. La interfaz es el dashboard existente en `app/dashboard.py` y `app/dashboard_ui.html`. Mantener las consultas actuales de costo por SKU como referencia de receta. Para los lotes crear consultas históricas diferenciadas. Los cambios de datos iniciados desde la app siguen el mecanismo de propuesta, confirmación y ejecución de `app/negocio/acciones.py` y `app/CLAUDE.md`. La primera entrega se limita al escritorio local.

| Elemento actual | Uso en el proyecto |
|---|---|
| `recetas`, `receta_detalle`, `maestro_insumos`, `vista_costo_sku` | Precargar una receta. Copiar cantidad, unidad, precio de referencia y fecha al crear el lote. Consultar la definición vigente en `scripts/migrate_costos_v2.py` y `scripts/migrate_costos_v3.py`. |
| XML de compras y `scripts/sync_compras.py` | Obtener el detalle de la compra. El importador resume ciertos gastos a una fila por factura y usa conflicto por folio y RUT. Para asignar una línea, identificarla por RUT emisor, tipo de DTE, folio y número de línea. Comprobar qué detalle ya persiste antes de añadir almacenamiento. |
| `gastos_operativos`, `cuentas_por_pagar`, `movimientos_banco` | Vincular gasto, obligación y pago. Una transferencia que liquida una factura es evidencia de pago de ese gasto. |
| `v_lineas_producto`, `atribucion_ingreso`, `app/negocio/precios_venta.py` y `costos.py` | Reutilizar la clasificación de cerveza, los litros, el tratamiento de logística facturada, PET y notas de crédito. Revisar cómo afectan cantidades y montos por separado. |
| Cotizaciones y precios del maestro | Ofrecerlos como estimaciones identificadas si falta la compra. La ficha conserva cuál se eligió y por qué. |

### Modelo mínimo propuesto

- **Lote y partidas.** Identificador interno estable, receta de origen, fecha de elaboración o estado «por confirmar», estado del lote y rendimiento. Por partida guardar concepto, cantidad, unidad, precio aplicado, importe aplicado y origen. Distinguir evidencia (factura, declaración, estimación) y base monetaria (neto conocido, exento, total informado con IVA pendiente). Usar decimal en PostgreSQL y Python. Redondear al presentar.
- **Documentos y asignaciones.** Una referencia estable vincula la partida con su fuente. Conservar neto afecto, exento, IVA, otros impuestos, total y monto utilizado cuando el documento los informe. Admitir compras parciales compartidas entre lotes. Definir explícitamente cómo se tratan descuentos y ajustes globales. Validar en una transacción que dos asignaciones simultáneas no consuman más cantidad o importe del disponible. La evidencia de un precio unitario se puede consultar en varios lotes sin consumir existencias. Distinguir esa referencia de una asignación efectiva.
- **Envasado y ventas.** Registrar fecha, formato, unidades, capacidad, litros perdidos y costo del servicio/envase. Permitir varias salidas del mismo lote. Vincular ventas por línea y cantidad entregada, incluso si una venta consume dos lotes. Si falta ese vínculo, mostrar margen estimado y su fundamento. La fecha y el estilo por sí solos no identifican un lote.
- **Cierre.** Una versión por período recoge fuentes, asignaciones directas, saldo por distribuir, litros, tarifa y reparto por cerveza. Borrador recalculable, cierre reproducible y corrección posterior con motivo y trazabilidad. Aplicar el mismo principio a correcciones de lotes finalizados. Identificar en pantalla qué información faltaba al cerrar.

## Secuencia de implementación

Cada etapa termina con una demostración, pruebas específicas y un commit en español. Los nombres de archivos nuevos son propuestas para discutir en la revisión.

### 1. Construir la ficha de lote y el costo histórico

- [ ] Preparar datos de prueba anonimizados en `tests/test_costos_lote.py`. Comprobar el caso en que cambia el precio del maestro después de registrar una cocción.
- [ ] Crear migración aditiva e idempotente en `scripts/migrate_costos_lotes.py` y cálculo en `app/negocio/costos_lote.py`. Contratos de negocio propuestos: crear lote desde receta, guardar consumo, calcular costo y cerrar lote.
- [ ] Añadir **Costos → Lotes** con un formulario breve y detalle expandible por partida en `app/costos_lotes_ui.js`. Previsualizar el cambio antes de confirmarlo y admitir reintentos sin duplicar el lote.
- [ ] Demostrar que la ficha histórica conserva su costo aunque mañana cambie la malta. Un lote antiguo sin fecha confirmada queda visible como tal. Con rendimiento desconocido o cero, el costo unitario queda pendiente.

### 2. Vincular documentos y envasar

- [ ] Incorporar selección de líneas de compra y gastos manuales. Reutilizar la lectura del XML ya importado; mantener intacta la secuencia de validación DTE. Probar una línea repartida entre dos lotes, una reimportación y dos confirmaciones concurrentes sobre el mismo saldo.
- [ ] Añadir salidas por formato y vínculo de lotes con ventas. Mostrar litros elaborados, envasados, perdidos y pendientes. Impedir que su suma exceda el volumen disponible. Si aparecen pérdidas después de un envasado parcial, documentar el ajuste de costo al cerrar el lote y conservar el importe anterior.
- [ ] Para Rubén Bustamante, la factura 968 registra 52 servicios por $33.800 netos, equivalentes a $650 cada uno. Presentarla como coincidencia para confirmar. Una vez vinculada, el documento respalda el costo de enlatado ya previsto. Probar que el total sigue siendo $33.800 por esas 52 unidades.
- [ ] En un barril distinguir acero retornable y PET, incluyendo envase cobrado aparte cuando corresponda. Ensayar una venta mixta con dos cervezas, logística y una devolución parcial.
- [ ] **Primera entrega utilizable.** Christian puede revisar la Witbier, abrir su respaldo y explicar el costo de cada formato aunque todavía desconozca el gasto de entrega.

### 3. Repartir diésel y TAG en el cierre mensual

- [ ] En `app/negocio/cierre_costos.py` y `tests/test_cierre_costos.py`, implementar vista previa del período por fecha de emisión para los gastos y por fecha de venta para los litros. Mostrar documentos incluidos y excluidos con motivo. Un abono bancario o pago de tarjeta no genera un segundo gasto.
- [ ] Por defecto, usar litros vendidos de cerveza de todos los estilos. Incorporar devoluciones físicas con su signo y distinguirlas de notas de crédito que solo corrigen precio. Listar formatos desconocidos para revisión. Si el denominador es cero, conservar el monto sin asignar.
- [ ] Calcular el fondo como gasto atribuible a reparto menos importes ya asignados directamente. Para el promedio inicial distribuir el fondo entre todos los litros. Si se habilita reparto directo por ruta, retirar también del denominador los litros cuya ruta quedó costeada íntegramente. Mostrar ambos saldos y reconciliar la suma con el total. Admitir retiros de insumos como destino de adquisición.
- [ ] En **Costos → Cierre mensual**, mostrar total facturado, IVA documentado, IVA tratado como recuperable, gasto aplicado, litros y costo por litro. Resolver diferencias de redondeo en la presentación para que el detalle sume el cierre. Una factura tardía debe proponer una revisión identificable del período.
- [ ] Demostrar el cierre de noviembre descrito abajo. El usuario puede abrir cada documento que origina la tarifa antes de confirmar.

### 4. Mostrar margen, administración y caja

- [ ] Reutilizar atribución de ingreso y costos del lote para mostrar por venta: ingreso neto de cerveza y logística, costo del volumen entregado, envase, reparto y saldo. Separar ventas con lote confirmado de aquellas valorizadas por referencia.
- [ ] Incorporar honorarios al resumen administrativo mensual por su importe bruto, con retención y pago vinculados cuando estén disponibles. Mostrar el resultado después de administración. Si se ofrece reparto administrativo por litro, rotularlo como estimado y evitar descontarlo nuevamente del resultado mensual.
- [ ] En el resumen de caja recuperar las cuotas de TGR de las obligaciones y pagos existentes. Mostrar capital, intereses, reajustes y multas cuando se conozcan. Una cuota sin desglose puede figurar como salida de caja con desglose pendiente. Validar que pagar capital reduzca la deuda y no genere otro costo de producción.
- [ ] Probar navegación desde una venta hasta lote, envasado y cierre. Comparar los totales del mes con ventas y gastos de origen. Antes de integrar ejecutar `python -m pytest -q` y probar la migración dos veces en una copia local. Para reversión, documentar cómo volver a la interfaz previa preservando las fichas ingresadas.

## Casos de aceptación para la revisión

| Caso | Resultado que debe poder reproducirse |
|---|---|
| Witbier, 540 L finales | Pilsen 75 kg ($73.526), trigo 35 kg ($65.462), avena 10 kg ($12.605), cáscara estimada 400 g ($10.084), naranja adicional ($30.000), Magnum 100 g ($3.990), S-33 500 g ($63.025 netos). Ingredientes $258.692. |
| Elaboración | Con mano de obra estimada $300.000 y servicios estimados $185.000, la receta actual da $743.692. La ficha propuesta agrega una vez la molienda de la factura 31726 ($2.647 netos): total aproximado $746.339. Los 540 L informados son rendimiento final. |
| Impuestos y respaldo | Levadura $75.000 con IVA, maquila $650 netos por lata, naranja adicional $30.000 informados y servicios con IVA por confirmar. El conjunto se presenta como costo estimado. |
| Lata y barril | Con el mismo rendimiento, una lata de 470 ml cuesta aproximadamente $1.300 con enlatado. El líquido de un barril de 30 L cuesta $41.463. Un costo de envase desconocido debe quedar visible como pendiente. |
| Noviembre de 2026 | Diésel $150.000 y TAG $72.223 totales, IVA documentado $25.484. Bajo el supuesto de recuperación completa: $196.739 / 1.795,44 L = $109,58/L. Base de caja facturada: $123,77/L. Etiquetar ambas bases. |
| Distribución mensual | Cream Ale 1.055,64 L, Scotch Ale 499,80 L, Witbier 210 L y Stout Café 30 L. La Witbier absorbe $23.011 por siete barriles en noviembre. Contabilizar ventas de diciembre en su propio cierre. |
| Margen | Un barril facturado a $75.500 netos, incluida logística, deja aproximadamente $30.749 después del líquido y el reparto medio, antes del envase y administración. Evitar sumar dos veces la logística facturada. |

Las cifras son casos de prueba de este diseño. Durante la puesta en marcha, presentar una vista previa antes de vincular facturas o crear lotes históricos en la base real.

## Preguntas concretas para Claude Code

1. ¿Qué línea de compra se conserva hoy tras la importación y qué dato se pierde? Señala la tabla o el punto del importador que usarías para resolver asignaciones parciales y notas de crédito de proveedor.
2. ¿Se puede simplificar el modelo anterior manteniendo costo histórico, asignaciones concurrentes seguras y correcciones trazables? Propón el conjunto mínimo de tablas y claves.
3. ¿Cómo conciliar litros vendidos con devoluciones físicas, muestras, ventas sin lote identificado y pérdidas de envasado? Indica qué casos afectan margen, volumen o ambos.
4. ¿Qué reglas actuales de atribución de logística y envase PET debemos probar para que el margen histórico y el nuevo puedan coexistir?
5. ¿Qué alcance entregarías primero para que Christian ingrese un lote en pocos pasos? Identifica operaciones manuales evitables, riesgos bloqueantes y decisiones contables que deba validar con su contadora, en especial el IVA recuperable del transporte.

**Respuesta de revisión solicitada:** indicar qué aprobarías, qué cambiarías y por qué; citar archivos del repositorio y proponer una prueba para cada riesgo importante. La decisión de implementar y el orden definitivo corresponden a Christian.
