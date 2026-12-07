# Revisión de Claude Code al plan de costos por lote

**Fecha:** 2026-12-06
**Revisa:** `docs/superpowers/plans/2026-12-06-costos-por-lote-y-cierre-mensual.md` (commit `2cdcc8d`)
**Autor de la revisión:** Claude Opus 5 (Claude Code)
**Decide el alcance y el orden:** Christian.

---

## Veredicto

**Apruebo el diseño. Objeto tres importes y una premisa.**

Antes de nada: **verifiqué los números del plan contra la base y cuadran todos**,
hasta el peso. No es un plan con cifras de adorno:

| Caso del plan | Lo que dice la base |
|---|---|
| Ingredientes Witbier $258.692 | Suma exacta del BOM: 73.526 + 65.462 + 63.025 + 30.000 + 12.605 + 10.084 + 3.990 |
| Receta actual $743.692 | 258.692 + 300.000 mano de obra + 185.000 servicios, los tres en `recetas` |
| Factura 968, 52 × $650 = $33.800 | Exacto en el XML: `Servicio Enlatado`, qty 52, IVA $6.422, total $40.222 |
| Litros nov-2026: 1.055,64 / 499,80 / 210 / 30 | Idéntico en `v_lineas_producto` filtrando `clase='cerveza'` |
| Diésel $150.000 y TAG $72.223 | Idéntico en `gastos_operativos` por `fecha_emision` de noviembre |
| Barril 30 L de líquido $41.463 | 746.339 / 540 × 30 = 41.463 |

---

## La premisa que objeto

El plan dice que el primer entregable es «una ficha de lote que permita
reconstruir cuánto costó la Witbier de 540 L». **Ese costo ya está calculado.**
`recetas` tiene la Witbier con sus 7 insumos, 540 L, mano de obra y servicios, y
de ahí salieron las propias cifras del plan.

Lo que falta no es el costo: es **el respaldo y la congelación**. Y eso se puede
medir:

- **5 de los 7 insumos tienen `precio_fecha_dte` en NULL**, o sea ningún
  documento detrás. Son **$181.176 de los $258.692 — el 70%**. Solo Malta Pilsen
  (20-nov) y Lúpulo Magnum (2-dic) tienen factura.
- Dos insumos llevan el documento **metido en el nombre**: `Trigo malteado claro
  Mundo Cervecero (factura 31726)` y `Avena Mundo Cervecero (factura 31726)`.
  Alguien ya necesitó el vínculo y no tenía dónde ponerlo.

Eso **refuerza** el plan, pero cambia cómo se vende: no es «reconstruir el
costo», es «ponerle documento al 70% que hoy no lo tiene y dejarlo fijo». Con
ese encuadre, el primer entregable es más chico y se puede demostrar.

---

## Tres objeciones que mueven un importe

### 1. La merma de la Witbier es 0% y en las otras cinco recetas es 5%

`recetas.merma_porcentaje` = `0.00` para Witbier; `5.00` para Cream Ale, Scotch
Ale, Stout Café/Cacao, Paint it Black y Wee Heavy Pistacho.

El plan usa 540 L como rendimiento final y de ahí saca $1.300 por lata de 470 ml
y $41.463 por barril. Con 5% de merma (513 L envasables) los mismos $746.339 dan
**$1.455/L**, o sea **$684 de líquido por lata ($1.334 con enlatado) y $43.646
por barril**: un 5,3% más.

Una de las dos cosas es falsa y hay que decidir cuál:

- Si 540 es el rendimiento final, entonces **las otras cinco recetas están
  aplicando 5% sobre una cifra que ya es final** y todos sus costos unitarios
  están sobreestimados.
- Si la Witbier también pierde 5%, su costo por lata está **subestimado**.

**Prueba:** un caso en `tests/test_costos_lote.py` con dos recetas idénticas y
merma 0% vs 5%, que fije el costo unitario esperado de cada una. Hoy no existe
ningún test que compare recetas con merma distinta.

### 2. El «IVA documentado $25.484» no sale de los documentos

El plan calcula la tarifa de transporte como
`(222.223 − 25.484) / 1.795,44 = $109,58/L`. Ese $25.484 **no está en la base**.

Lo que hay en `gastos_operativos` de noviembre:

| | Neto | Total | Diferencia |
|---|---:|---:|---:|
| Diésel (4 docs, tipo 33) | $134.106 | $150.000 | $15.894 |
| TAG (3 docs tipo **34 exenta**, 1 tipo 33) | $16 | $72.223 | $72.207 |

- Los tres TAG de tipo 34 son **facturas exentas**: neto 0, sin IVA. Correcto.
- El cuarto peaje (Autopista Central, folio 14432026) trae neto **$16** sobre
  total $6.122. Eso no es un neto: el importador guardó `MntNeto` y **perdió
  `MntExe`**, que es donde va casi todo el documento.
- $25.484 es, con mucha precisión, **19% del neto del diésel**
  ($134.106 × 0,19 = $25.480). Pero la diferencia que los documentos declaran es
  $15.894, no $25.480. El hueco de ~$9.600 es casi seguro **impuesto específico
  al combustible**, que no es IVA y no se recupera igual.

Entonces no hay una tarifa, hay tres, y el plan solo rotula dos:

| Supuesto | Fondo | Tarifa |
|---|---:|---:|
| IVA al 19% del neto del diésel (el del plan) | $196.739 | $109,58/L |
| **IVA que los documentos declaran** | $206.329 | **$114,89/L** |
| Nada recuperable (base caja, ya en el plan) | $222.223 | $123,77/L |

La del medio falta y es la única de las tres que se puede defender con el
documento en la mano. **Hasta que la contadora decida, la tarifa que yo
publicaría es $114,89/L**, no $109,58.

**Prueba:** un caso de cierre con un diésel que trae impuesto específico y un
peaje con `MntExe`, que verifique que el fondo usa el IVA declarado y no
`neto × 0,19`.

### 3. Una nota de crédito de proveedor se pierde en silencio

`scripts/sync_compras.py:376` y `:393` insertan con
`ON CONFLICT (folio, rut_emisor) DO NOTHING`, y el índice que respalda eso es
`uq_gastos_folio_rut (folio, rut_emisor)` — **sin `tipo_documento`**.

Las series de folios son por tipo y por emisor. Si Rubén Bustamante emite una
nota de crédito folio 968 sobre su factura 968, el `INSERT` **no hace nada y
nadie se entera**: el gasto queda sin corregir y la ficha del lote sigue
cobrando $33.800 que ya fueron devueltos.

Hoy no ha pasado — `gastos_operativos` solo tiene tipos 33 y 34, ninguna 61 —
así que es un riesgo latente, no un error vivo. Pero el plan introduce
precisamente las notas de crédito de proveedor, así que lo activa.

**Arreglo:** el índice pasa a `(tipo_documento, folio, rut_emisor)` y el
`ON CONFLICT` a los tres campos. Migración aditiva.
**Prueba:** importar una factura y una NC del mismo proveedor con el mismo folio
y comprobar que quedan **dos** filas.

---

## Las cinco preguntas

### 1. ¿Qué línea de compra se conserva y qué se pierde?

**No se conserva ninguna línea de compra.** Lo comprobé:

- `dte_lineas` tiene 319 filas y **las 319 son de ventas** (cero filas sin
  `ventas` que las respalde). La capa de evidencia `dte_*` cubre ventas y nada
  más. `dte_archivos`: igual, 0 compras.
- `sync_compras.py` hace solo dos cosas con el detalle:
  - `procesar_insumos` (línea 315): **`UPDATE maestro_insumos`** del precio. El
    precio anterior se pierde — no hay historia, solo `precio_fecha_dte`. Eso sí,
    el `UPDATE` está bien protegido con `precio_fecha_dte <= fecha`, así que una
    factura vieja no pisa un precio nuevo.
  - `procesar_lineas_no_insumo` / `procesar_gasto`: **una fila por documento** en
    `gastos_operativos`, con la descripción colapsada.

Lo que se pierde, concretamente: `NroLinDet`, `QtyItem`, `UnmdItem`, `PrcItem` y
`MontoItem` de cada línea; `MntExe`; el IVA como campo propio (`gastos_operativos`
solo tiene `monto_neto` y `monto_total`, ambos `integer`); y el `CodImpAdic` de
compras.

**Lo salva una cosa:** el XML está en disco en `facturas-compras/` y no se borra
nunca. Así que **no hay que volver a bajar nada del SII** para reconstruir el
detalle histórico: se re-parsea de los 28 archivos que ya están.

**Dónde pondría la asignación parcial:** no en `dte_lineas`. Su índice único es
`idx_dte_lineas_unica (tipo_documento, folio, nro_linea)`, **sin RUT emisor**:
sirve para ventas, donde Zigurat es el único emisor, pero en compras dos
proveedores con el mismo folio se pisarían. Para ser justo: hoy esa colisión no
existe — revisé los 143 documentos de `gastos_operativos` y no hay ningún folio
repetido entre dos proveedores. El punto es que el índice no puede evitarla, no
que ya haya ocurrido. Para compras hace falta una tabla con la clave que tú mismo
propones, `(rut_emisor, tipo_documento, folio, nro_linea)`, que es la correcta.

### 2. ¿Se puede simplificar el modelo?

Sí, bastante. Yo entregaría **cuatro tablas**, no el modelo completo:

| Tabla | Clave | Para qué |
|---|---|---|
| `compra_lineas` | `(rut_emisor, tipo_documento, folio, nro_linea)` | La línea tal como la emitió el proveedor, re-parseada del XML. Capa de evidencia: se escribe una vez y nadie la corrige, igual que `dte_lineas` |
| `lotes` | `id` serial | Receta de origen, fecha o «por confirmar», litros elaborados, estado |
| `lote_partidas` | `id` serial, FK a `lotes` | Concepto, cantidad, unidad, precio aplicado, importe aplicado, `origen` (`linea_compra` / `manual` / `estimado_maestro`), y FK opcional a `compra_lineas` |
| `lote_salidas` | `id` serial, FK a `lotes` | Envasado: fecha, formato, unidades, litros, pérdidas |

Lo que dejaría **fuera de la primera entrega**: la tabla de versiones del cierre,
el reparto por ruta, y las correcciones con motivo. Para eso ya hay un patrón en
el proyecto que funciona y es más barato: **la capa derivada que se recalcula
entera**, como `atribucion_ingreso` con `scripts/calcular_atribucion.py`. El
rollback es volver a correrla, y por eso no se versiona. El mismo criterio aplica
al cierre mensual: borrador recalculable, sin tabla de versiones, hasta que haga
falta.

Sobre las **asignaciones concurrentes**: aquí el usuario es una persona en un
dashboard de `localhost`. Un `SELECT ... FOR UPDATE` sobre la fila de
`compra_lineas` dentro de la transacción basta y son tres líneas. Pedir una
prueba de «dos confirmaciones concurrentes» como criterio de aceptación de la
primera entrega es sobre-ingeniería para este caso; la dejaría para cuando haya
dos usuarios.

### 3. Litros vendidos, devoluciones, muestras y pérdidas

Hay que separar dos cosas que el plan ya intuye pero mezcla en una lista:

| Caso | Afecta volumen | Afecta margen | Cómo se reconoce hoy |
|---|---|---|---|
| NC que corrige **precio** | no | sí | `ventas` tipo 61 con `folio_referencia`; ya baja `monto_*_ajustado` |
| NC por **devolución física** | sí | sí | **no se distingue** de la anterior |
| Muestras y regalos | sí | no (no hay ingreso) | **no existe en la base** |
| Venta sin lote identificado | no | estimado | `v_lineas_producto` da litros y cerveza, pero no lote |
| Pérdida de envasado | sí | sí (sube el costo unitario) | **no existe** |

**El problema de fondo:** una NC no dice si volvió el líquido. Y sin eso, los
litros del denominador del cierre no se pueden corregir sin inventar. Lo
resolvería con un campo explícito en la NC al importarla — `devolucion_fisica
boolean` — que el usuario marca, en vez de deducirlo. Son 52 NC históricas; se
marcan a mano una vez o se dejan en NULL y se reportan.

Y una regla para el cierre: **lo que no se sabe no se reparte**. Si hay litros
sin clasificar, el monto correspondiente queda sin asignar y se muestra, como ya
hace `calcular_atribucion.py` con los 3 documentos de `logistica_no_repartible`.
Coincido con tu «si el denominador es cero, conservar el monto sin asignar» y lo
extendería a «si el denominador es dudoso, también».

### 4. Qué reglas de logística y PET hay que probar

Las tres que pueden hacer que el margen histórico y el nuevo se contradigan:

1. **La logística facturada ya está en el ingreso.** `v_ingreso_producto` suma
   línea de producto + logística a prorrata. Si el margen nuevo le resta además
   un reparto de diésel/TAG, hay que tener claro que **son cosas distintas**: la
   línea «Logistica» de la factura es desglose tributario para bajar el ILA, no
   un servicio. Tu caso de aceptación lo dice («evitar sumar dos veces la
   logística facturada») y es el riesgo número uno.
2. **PET y CO2 son pass-through.** `app/negocio/clasificacion_lineas.py` los
   clasifica (`RE_PET`, línea 144; `co2`, línea 33) y quedan fuera de la base de
   reparto. Si el costo del envase entra a la ficha del lote, hay que asegurar
   que **no entre también como ingreso de cerveza**.
3. **Barriles de 20 y 25 L.** Todos son de 30 L despachados a medias, y
   `precios_venta.py` normaliza a 30 L equivalente. El costo del lote tiene que
   usar **litros reales**, no barriles contados.

**Tests que no se pueden romper y hay que correr sobre la versión integrada:**
`tests/test_negocio_precios.py`, `test_atribucion_ingreso.py`,
`test_calcular_atribucion.py`, `test_clasificacion_lineas.py`,
`test_linea_canonica.py`, `test_negocio_ingreso_producto.py`.

### 5. Qué alcance entregaría primero

**Una sola cosa: la ficha de lote con precio congelado, sin vínculo a
documentos.**

1. Migración aditiva: `lotes` + `lote_partidas`.
2. «Crear lote desde receta»: copia cantidad, unidad y precio vigente del
   maestro **con su fecha**, y los congela.
3. En la ficha, cada partida muestra su `origen`. Las cinco de la Witbier que no
   tienen `precio_fecha_dte` salen rotuladas **«estimado, sin documento»**.
4. Demostración: crear el lote de la Witbier, cambiar a mano el precio de la
   Malta Pilsen, y ver que la ficha **no se mueve**.

Eso es chico, se demuestra en una pantalla, y resuelve el 70% sin respaldo que es
el problema real. El vínculo a `compra_lineas` viene después, y necesita primero
la tabla nueva y el re-parseo de los 28 XML.

**Operaciones manuales evitables:** que Christian teclee cantidades que ya están
en la receta. Que elija insumo de una lista de 53 cuando la receta ya sabe cuáles
son.

**Riesgos bloqueantes:** ninguno para este alcance. El único riesgo real aparece
en la etapa 2, cuando se toque el importador de compras — y ahí la regla del
proyecto es dura: **la capa de evidencia no se corrige**. `compra_lineas` se
escribe del XML y punto.

**Decisiones que necesitan a la contadora:**

1. **El IVA del transporte** (objeción 2): si el impuesto específico al
   combustible se recupera o no. Mueve la tarifa entre $109,58 y $123,77 por
   litro, un 13%.
2. **Si el TAG exento entra al costo por su total.** Son $66.101 de noviembre
   sin IVA que recuperar.
3. **Los honorarios por su bruto o por su neto de retención**, que el plan ya
   plantea en la etapa 4.

---

## Lo que apruebo tal cual

- La distinción **evidencia / asignación efectiva**, y que consultar un precio
  como referencia no consuma existencias. Es la idea más valiosa del plan.
- **Litros por fecha de venta, gastos por fecha de emisión.** Correcto y no
  obvio.
- «Un abono bancario o pago de tarjeta no genera un segundo gasto», y que pagar
  capital de TGR reduzca deuda sin crear costo de producción.
- «La fecha y el estilo por sí solos no identifican un lote».
- Que la suite se corra **sobre la versión que se pretende integrar**.
- Mostrar en pantalla qué información faltaba al cerrar.

## Lo que cambiaría del plan

| Qué | Por qué |
|---|---|
| Reencuadrar la entrega 1 como «respaldo y congelación», no «reconstrucción» | El costo ya está; el 70% sin documento es el problema |
| Resolver la merma de la Witbier **antes** de publicar cualquier costo unitario | Mueve un 5,3% todos los importes por lata y por barril |
| Cambiar la tarifa de referencia a $114,89/L y rotular el supuesto | $25.484 no está en los documentos |
| Arreglar el índice de `gastos_operativos` antes de tocar NC de proveedor | Hoy una NC de proveedor se pierde en silencio |
| Sacar de la entrega 1 la concurrencia, las versiones del cierre y el reparto por ruta | Un usuario, un `localhost`; el patrón de recálculo entero ya existe y es más barato |
| No tocar `dte_lineas` para compras | Su índice único no tiene RUT emisor |
