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

---

# Adenda del 2026-12-07 — tres cosas que investigué y una que corrijo

Christian pidió mirar bien el desglose de los impuestos al combustible, y aportó
dos datos del proceso que no están en ninguna parte del repositorio: el
rendimiento real del fermentador y el enlatado de la Witbier. Esto cambia la
objeción 2 (**estaba equivocada**) y le da respuesta a la objeción 1.

## A. Corrijo la objeción 2: el IVA de $25.484 sí sale de los documentos

**Codex tenía razón y yo estaba equivocado.** Mi error: leí los dos campos que
guarda el importador (`monto_neto` y `monto_total`) en vez de abrir el XML.

Abriendo los cuatro XML del diésel aparece el `<IVA>` declarado:

| Folio | Emisor | Neto | IVA declarado | Impuesto específico | Total |
|---|---|---:|---:|---:|---:|
| 124150 | Río Serrano | 37.245 | 7.077 | **−4.322** | 40.000 |
| 124781 | Río Serrano | 34.813 | 6.615 | **−1.428** | 40.000 |
| 128003 | Río Serrano | 34.782 | 6.609 | **−1.391** | 40.000 |
| 297738 | Comercial CL | 27.266 | 5.180 | **−2.446** | 30.000 |
| | | **134.106** | **25.481** | **−9.587** | **150.000** |

Más los $3 de IVA del peaje tipo 33 de Autopista Central: **$25.484 exactos**, el
número de Codex al peso.

Y la tarifa de Codex también es correcta: el costo es lo pagado menos el IVA
recuperable, no el neto. Diésel $150.000 − $25.481 = $124.519. Peajes $72.223 −
$3 = $72.220. Fondo **$196.739**, y 196.739 / 1.795,44 = **$109,58/L**.

**Retiro mi $114,89/L.** Salía de restar `total − neto`, que no es el IVA.

## B. Por qué `total − neto` no daba el IVA: el impuesto es negativo

La respuesta está escondida en un campo de texto libre del XML. Factura 124150,
`<DscItem>`:

```
IE Base: 108.6600 - IE Variable: -279.2562 - Impuestos Especifico Negativo -4322 CLP
```

Es el **MEPCO**: el impuesto específico tiene un componente base y uno variable
que puede ser negativo, y en el diésel lleva en terreno negativo desde 2022. En
estas cuatro facturas el impuesto específico **no es un costo, es un descuento de
$9.587** que ya viene aplicado en el precio de surtidor:

```
37.245 (neto) + 7.077 (IVA) − 4.322 (IE negativo) = 40.000 (total)
```

Tres consecuencias prácticas:

1. **El dato estructurado del XML está inservible.** `<ImptoReten><TipoImp>28`
   trae `<MontoImp>1</MontoImp>` — un peso. El emisor no pone el monto real en el
   campo; solo en el texto de `DscItem`. **No se puede parsear el impuesto
   específico de forma confiable**, y no hace falta: `total − IVA` da el costo.
2. **No hay impuesto específico que recuperar.** La franquicia del art. 7 de la
   Ley 18.502 permite recuperarlo a las empresas afectas a IVA, pero el art. 5
   inciso 2 **excluye el combustible usado en vehículos que transitan por vía
   pública** — que es el caso del reparto de Zigurat. Y además, cuando el
   componente variable es negativo, lo que corresponde declarar es un **débito**,
   no un crédito: pedirlo sería pagar.
3. **Lo único que se recupera es el IVA**, los $25.481. Ahí sí Zigurat está
   afecto y el diésel de un vehículo de reparto no cae en la exclusión del art.
   23 N°4 de la ley del IVA, que apunta a automóviles y station wagons.

**Conclusión para la contadora:** la pregunta no es «¿se recupera el impuesto
específico?» (en noviembre es negativo, no hay nada que recuperar). La pregunta
es **«¿se está declarando el IVA de estos $150.000 como crédito fiscal?»**. Si sí,
la tarifa es $109,58/L. Si no, es $123,77/L. **Investigado, con esto se decide.**

> Fuentes: [Ley 18.502 y la exclusión de vía pública (jurisprudencia SII)](https://www.sii.cl/pagina/jurisprudencia/judicial/2012/codigo/jj2914.htm) · [Reporte tributario CET U. de Chile sobre recuperación del IEPD](https://www.cetuchile.cl/reportetributario/pdf/rt180.pdf) · [Oficio SII 1414/2026: el impuesto recuperable no es costo ni gasto](https://buscadortributario.cl/doc/oficio/1414/2026) · [Hacienda sobre el impuesto negativo del MEPCO y su declaración como débito](https://www.cndc.cl/2022/index.php/blog/148-hacienda-pondra-en-marcha-formula-de-solucion-para-deudas-por-impuesto-negativo-del-mepco)

## C. El rendimiento no es un porcentaje de merma: son barriles

Dato del productor (2026-12-07): **de un fermentador salen siempre 18 barriles de
30 L = 540 L.** En una cerveza lupulada tipo IPA salen **17 barriles = 510 L**,
porque el lúpulo absorbe cerveza.

Eso resuelve la objeción 1, y al revés de lo que yo suponía: **el 0% de la
Witbier es correcto y el 5% de las otras cinco está mal.** `litros_lote_estandar`
ya es 540, o sea los 18 barriles; aplicarle 5% encima da 513 L, que no
corresponde a ningún caso real. Y para una lupulada la merma no es 5% sino 5,56%
(30/540).

Impacto, con los costos que hay hoy en la base:

| Cerveza | Costo del lote | $/L hoy (513 L) | $/L con 18 barriles | $/L con 17 barriles |
|---|---:|---:|---:|---:|
| Cream Ale | 683.682 | 1.333 | **1.266** | 1.341 |
| Scotch Ale | 733.980 | 1.431 | **1.359** | 1.439 |
| Stout Café/Cacao | 844.986 | 1.647 | **1.565** | 1.657 |
| Wee Heavy Pistacho | 934.963 | 1.823 | **1.731** | 1.833 |
| Paint it Black | 994.334 | 1.938 | **1.841** | 1.950 |
| Witbier | 743.692 | 1.377 | 1.377 | 1.458 |

Para una no lupulada el modelo actual **sobreestima el costo un 5,3%**. En un
barril de Cream Ale son $39.990 contra $37.982 reales: **$2.008 de más por
barril**.

**El cambio de modelo:** `recetas.merma_porcentaje` se reemplaza por
`barriles_por_lote` (18 o 17). Es el dato que el productor conoce y dice sin
dudar; el porcentaje es una traducción que nadie verifica. Los litros envasables
pasan a ser `barriles_por_lote × 30`.

**Resuelto por el productor el 2026-12-07:** son 17 barriles **solo las IPA**;
todo lo demás, 18. Y no es la cantidad de lúpulo lo que manda —yo había mirado
los gramos del BOM, que es el proxy equivocado—, sino el dry-hopping, que es el
que absorbe cerveza.

Ninguna de las seis recetas cargadas es una IPA, así que **las seis quedan en
18**:

- **Paint it Black no es la Black IPA.** Es una Imperial Stout con frambuesa y
  vainilla. Sus 500 g de Magnum son amargor de cocción, no dry-hopping. El alias
  `"ris": "Paint it Black"` ya lo decía bien.
- **La Black IPA se llama «In My Darkest Hours»** y no se produce desde
  ago-2025. No tiene receta cargada; cuando se cargue va con 17. En las facturas
  siempre se escribió «Black IPA» (47 líneas entre abr-2024 y ago-2025), nunca
  por su nombre propio, así que el clasificador la reconoce sin tocar nada.

**Implementado** en `scripts/migrate_barriles_por_lote.py`: la columna
`merma_porcentaje` se fue, `recetas.barriles_por_lote` la reemplaza y
`vista_costo_sku` calcula sobre `barriles_por_lote × 30`. Los costos por SKU ya
bajaron: el barril de Cream Ale pasó de $39.990 a **$37.982** y el de Scotch Ale
de $42.930 a **$40.777**.

**Prueba:** dos recetas idénticas con 18 y 17 barriles, fijando el costo unitario
esperado de cada una. Y un test que falle si alguna receta queda con
`barriles_por_lote` fuera de (17, 18).

## D. El enlatado tiene una merma grande y nadie la estaba contando

Christian mandó a enlatar **un barril de 30 L de Witbier**. La factura 968 de
Rubén Bustamante cobra **52 unidades** a $650. Él recuerda «unas 54».

La lata del catálogo es de **470 cc** (`scripts/migrate_atribucion_ingreso.py:150`:
«todas las latas de 470cc»).

| | Litros envasados | Merma | Costo del líquido por lata | Con maquila |
|---|---:|---:|---:|---:|
| 52 latas (lo facturado) | 24,44 L | **5,56 L — 18,5%** | $797 | **$1.447** |
| 54 latas (el recuerdo) | 25,38 L | 4,62 L — 15,4% | $768 | $1.418 |
| Sin merma (el cálculo del plan) | 30 L | 0 | $650 | $1.300 |

**El plan subestima la lata en $147, un 11,3%**, porque reparte el costo del
barril sobre 30 L envasados cuando solo 24,44 llegaron a la lata.

**Resuelto por Christian el 2026-12-07:**

1. **Son 52**, las de la factura. Queda cargado así.
2. **Los $650 incluyen la lata.** Rubén cobra el envase junto con el trabajo en
   una sola línea, y por eso no hay ninguna compra de latas en los XML: no falta
   ninguna. El costo del formato está completo con ese insumo, y agregar una lata
   aparte sería contar el envase dos veces. **Así que el $1.445 es el costo
   final de la lata, no un piso.**

Queda una sola duda, y no es de plata todavía: **si un 18,5% es la merma normal
de esa línea** o fue mala suerte de la primera corrida. Hoy está cargada como
estándar del formato (`sku.unidades_por_barril = 52`); si la próxima corrida
rinde distinto, el dato pasa a ser de cada salida y no del formato. Eso lo dirá
la segunda vez que se enlate, no la base de datos.

Y una consecuencia para el modelo que esto deja clara: **la merma de envasado no
es un atributo de la receta, es de cada salida.** El lote de Witbier dio sus 18
barriles —como toda cerveza que no sea IPA—; 17 salieron como barril y uno se
enlató, y ese perdió 18,5%. Eso va en `lote_salidas`, con sus litros entrados y
sus unidades salidas, no en `recetas`.

**Confirmado por Christian el 2026-12-07: son 52 latas, las de la factura 968.**
Cargado como estándar del formato en `sku.unidades_por_barril`
(`scripts/migrate_sku_lata.py`), a falta todavía de la tabla `lote_salidas`.

## Qué cambia en las recomendaciones

| Antes | Ahora |
|---|---|
| Tarifa de transporte $114,89/L | **$109,58/L** (la de Codex). La duda real es si se declara el IVA |
| «La merma de la Witbier puede estar mal» | **La Witbier está bien; las otras cinco están mal.** Cambiar el modelo a barriles |
| Lata de Witbier $1.300 | **$1.447** con 52 latas, y la merma de envasado va en la salida, no en la receta |

Lo que no cambia: el 70% de la Witbier sigue sin documento, el importador sigue
perdiendo `MntExe` y el detalle de línea, y el índice de `gastos_operativos`
sigue sin `tipo_documento`.
