---
paths:
  - "scripts/import_transferencias.py"
  - "scripts/conciliar_banco.py"
  - "scripts/flujo_caja.py"
  - "scripts/importar_pagos_excel.py"
  - "scripts/lint_estado_pago.py"
  - "scripts/migrate_normalizar_rut_banco.py"
  - "scripts/migrate_conciliacion_auditable.py"
  - "app/negocio/grupos_empresas.py"
  - "transferencias/**"
  - "banco-itau/**"
  - "tests/test_conciliar_banco.py"
  - "tests/test_flujo_caja.py"
---

# Conciliación bancaria

Orden de los pasos (cada uno es una skill del proyecto):

```
1. Descargar las transferencias recibidas del Itaú → banco-itau/recibidas/
2. /importar-transferencias  →  movimientos_banco
3. /conciliar-banco          →  cruza transferencias con facturas, confirmar → fecha_pago
4. /flujo-caja               →  proyección 4 semanas (usa avg dias_pago + cuentas_por_pagar)
5. /agregar-gasto            →  registrar gastos futuros para mejorar proyección
```

Las transferencias realizadas se archivan en `banco-itau/realizadas/` y las
cartolas históricas en `banco-itau/historicas/`. La carpeta completa está
excluida de Git. Las exportaciones de transferencias se distinguen por las
columnas «Banco origen» (recibidas) y «Banco destino» (realizadas). El
importador usa `transferencias/` si la carpeta nueva no tiene planillas.

`python scripts/conciliar_banco.py --simular` corre el análisis completo y
muestra qué cambiaría sin escribir nada. Vale la pena antes de confirmar: el
reporte marca los calces cruzados y los desempates, que son los dos que
conviene mirar con ojo.

RUTs en `movimientos_banco` se normalizan al formato `77126823-4` (con guión,
sin puntos). Lo garantizan dos cosas: `import_transferencias` normaliza al
insertar y `migrate_normalizar_rut_banco.py` dejó el histórico limpio
(730 filas, 2026-11-30). El conciliador además normaliza al leer, así que una
fila sucia no rompe el calce, pero la columna se consulta a mano y debe estar
canónica.

> El estado de pago sigue siendo `ventas.fecha_pago` — la tabla `conciliaciones`
> es solo evidencia bancaria de respaldo. Ver la sección "Estado de pago de
> facturas" en `.claude/CLAUDE.md`, que se carga siempre.

## Cómo elige el conciliador (2026-11-30)

Busca el calce **más fuerte**, no el primero que aparece. Los niveles, de más
fuerte a más débil:

1. 1 factura del RUT que transfirió, por el monto exacto
2. 1 factura de una **empresa hermana** (mismo grupo), por el monto exacto
3. N facturas del RUT que transfirió, que sumadas dan el monto
4. N facturas de una empresa hermana, que sumadas dan el monto

Gana el primer nivel que tenga alguna opción, con `N` hasta 6. Que el RUT propio
vaya antes que el hermano **dentro de cada tamaño**, y no antes de todo, es lo
que arregla el caso que originó esto: el abono de $310.002 del 12-nov salió de
Inversiones, que no tenía ninguna factura propia por ese monto pero sí dos que
sumadas daban justo eso, mientras A&C tenía una exacta sin pagar (folio 4805).
**Una factura por el monto justo es evidencia; una suma de dos es una
coincidencia aritmética.**

Antes de buscar, dos cosas quedan fuera de la bolsa:

- **Facturas emitidas después del abono.** Nadie paga lo que todavía no existe.
  No se verificaba, y como los abonos sin conciliar arrancan en enero de 2024,
  el script emparejaba abonos viejos con las facturas de noviembre de 2026: la
  simulación del 2026-11-30 proponía 13 calces y **los 13 eran de ese tipo**,
  16 facturas que habrían quedado con `fecha_pago` anterior a su propia emisión
  y `dias_pago` negativo. Con la guarda, la misma corrida propone 1.
- **Facturas con saldo 0** (anuladas por nota de crédito). Misma regla que la
  query canónica de pendientes.

Y una factura ya asignada en la corrida no se vuelve a ofrecer: las hermanas
facturan el mismo día por el mismo monto, así que dos abonos iguales podían
quedar los dos pegados al mismo folio. El segundo cae en revisión manual — una
`fecha_pago` inventada es peor que un pendiente visible.

### Grupos de empresas — se declaran, no se deducen

`app/negocio/grupos_empresas.py`. Hoy hay uno solo: **A&C Servicios
Gastronómicos (76364354-9) + Inversiones y Servicios Gastronómicos
(76701686-7)**, el grupo que Christian llama "Santa Cebada".

**Nunca se infiere por parecido de nombre.** Dos razones sociales parecidas no
son el mismo grupo, y un falso positivo acá marca como pagada una factura que
nadie pagó: el error más caro que puede cometer este módulo. Para agregar un
grupo hace falta que Christian lo confirme.

Evidencia del que hay: en todo 2026 el grupo emitió 7 facturas de
$310.000/$310.002 y recibió exactamente 7 transferencias de esos montos, pero
A&C emitió 5 y transfirió 3, mientras Inversiones emitió 2 y transfirió 4.

### Desempate por patrón de pago

Cuando varias facturas calzan por el mismo monto en el nivel ganador, gana la
que queda **más cerca del promedio de días de pago del cliente**
(`flujo.obtener_avg_dias_por_cliente`). Sin promedio para ese cliente cae a
FIFO, que es el criterio de base y también el desempate del desempate (dos
opciones que puntúan igual → la más antigua, para que el resultado sea
determinista).

Antes ganaba siempre FIFO, que no es información: es el orden en que estaban en
la lista. Ébano (77352780-6) paga entre 6 y 9 días; el único abono de $188.750
del año calzaba con dos facturas idénticas y FIFO le dio la de 54 días (folio
4730) en vez de la de 5 (folio 4776). El monto adeudado quedaba igual, pero el
folio y la antigüedad no, **y ese 54 ensucia el promedio con que se proyecta la
caja** — el mismo promedio que ahora decide el desempate.

### Cómo auditar un calce después

`conciliaciones` guarda **cómo** se decidió, no solo qué se decidió:

| Columna | Qué dice |
|---|---|
| `rut_pagador` | quién transfirió (puede no ser el RUT de la factura) |
| `metodo_calce` | `rut_propio` o `grupo_empresas` |
| `desempate` | `patron_pago`, `fifo`, o NULL si no había nada que desempatar |

Las filas anteriores al 2026-11-30 están en NULL a propósito: no sabemos cómo se
decidieron y rellenarlas con un valor inventado sería peor que dejarlas vacías.

## Los gastos: el espejo, con una regla más estricta

`python scripts/conciliar_gastos.py --simular` cruza los **cargos** del banco
con `cuentas_por_pagar` (`app/negocio/conciliacion_gastos.py`). Existe porque
los pagos enviados no se cruzaban con nada: cada gasto se marcaba a mano, y el
que se olvida queda inflando los pagos previstos de la sección Caja.

**Calzar por monto no es prueba, y acá eso se respeta literalmente.** Solo se
aplica solo un calce donde el gasto **ya tenía guardado el RUT** del cargo y el
monto es idéntico. Todo lo demás se propone y lo confirma una persona. El RUT
se va llenando con cada confirmación (`rut_proveedor`, que la migración
`migrate_conciliar_gastos.py` agregó), así que el primer uso no automatiza nada
y de ahí en adelante sí.

La primera simulación (2026-12-02), con una ventana de 75 días y "monto exacto =
seguro", daba por pagados con total confianza **dos gastos equivocados**: "TAG y
Autopistas" contra una transferencia a María Soledad y "Estacionamiento furgón"
contra un retiro del propio Christian, cada uno por pura coincidencia de monto.
La ventana quedó en −20/+30 días y esos dos casos son tests de regresión.

**El nombre no se usa nunca**, ni siquiera como pista. "Conrado Nelson Riquelme
Gonzalez" no se parece a "Estacionamiento furgón" y era el mismo pago; dos
proveedores de nombre parecido no son el mismo. La evidencia queda en
`cuentas_por_pagar.movimiento_banco_id`, con un índice único: un cargo no puede
figurar como el pago de dos gastos.

## El folio viene en el aviso del banco — y no se usa. Por qué

Los avisos de transferencia que llegan al Gmail de Christian traen el folio en
el campo de comentario, con nombre y todo: BCI manda `Mensaje: pago fact 4834`,
Santander manda `Comentario para el destinatario: 4831`. Es evidencia mucho
mejor que adivinar por monto — **y aun así no se construyó**. Las tres razones,
medidas el 2026-11-30:

1. **Cobertura 21%.** Entre septiembre y noviembre llegaron 22 avisos de
   transferencia recibida (BCI, Santander, Scotiabank) contra 104 abonos en
   `movimientos_banco`. Los avisos de BancoEstado que aparecen en la búsqueda
   son de la CuentaRUT personal de Christian y son transferencias *enviadas*:
   no sirven. El Itaú, que es el banco que recibe, no manda aviso al emisor.
2. **Cero cobertura en los casos que importan.** A&C e Inversiones —las dos
   empresas que originaron este trabajo— no generan ningún aviso. Los clientes
   que sí avisan son los que ya calzan por monto sin ayuda.
3. **El mecanismo tiene que correr solo.** `conciliar_banco.py` se ejecuta desde
   la consola y desde el dashboard, sin agente en la línea. El conector de Gmail
   solo existe dentro de una sesión de Claude; leerlo desde el script exigiría
   credenciales de Google API, OAuth y un secreto nuevo en `.env` para resolver
   1 de cada 5 abonos.

Lo que sí vale: cuando un abono queda en revisión manual, **buscar el aviso en
Gmail a mano es el camino más rápido** para saber qué factura era. El comentario
del cliente es la verdad; el monto es una inferencia.
