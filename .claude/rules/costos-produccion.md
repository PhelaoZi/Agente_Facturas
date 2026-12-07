---
paths:
  - "scripts/costo_sku.py"
  - "scripts/cargar_receta*.py"
  - "scripts/cargar_sku.py"
  - "scripts/actualizar_insumo.py"
  - "scripts/migrate_costos_*.py"
---

# Costos de producción (capa B)

Calcula el costo unitario real de cada SKU vendible (cerveza × formato)
combinando insumos de líquido + envasado + mano de obra + servicios
variables del lote.

## Tablas

| Tabla | Propósito |
|-------|-----------|
| `maestro_insumos` | Catálogo de insumos con `categoria` (malta, lupulo, levadura, adjunto, clarificante, envase, tapa, etiqueta, caja) y `precio_neto_unitario`. `precio_fecha_dte` = fecha de la factura que fijó ese precio: `sync_compras` solo lo pisa con una factura igual o más nueva, así que reimportar una compra vieja no lo retrocede. |
| `recetas` | Una fila por cerveza, con `costo_mano_obra_lote`, `costo_servicios_lote` y `barriles_por_lote`. Los litros envasables son `barriles_por_lote × 30`, no un porcentaje de merma: ver abajo. |
| `receta_detalle` | BOM de líquido por receta. |
| `formatos` | Catálogo plano: Botella 330ml / Barril 30L acero / Barril 30L PET / Lata 470ml. |
| `sku` | Una fila por (receta, formato, unidades_caja). Caja 12 y caja 24 son SKUs distintos. `unidades_por_barril` dice cuántas unidades vendibles sale de UN barril cuando el formato pasa por una línea que pierde líquido (52 en la lata de 470 cc); en NULL, el costo se reparte por capacidad nominal, que es lo correcto para barriles y botellas. |
| `sku_envasado` | BOM de envasado por SKU. Vacío para barriles retornables. |

## Vista

`vista_costo_sku` entrega `costo_liquido_unitario`, `costo_envasado_unitario`
y `costo_total_unitario` por cada SKU activo. **Nunca calcular costo a mano** — consultar siempre la vista.

## Flujo de uso

```
/actualizar-precio-insumo  → mantiene maestro_insumos
/cargar-receta             → mantiene recetas + receta_detalle
/cargar-sku (CLI)          → mantiene sku + sku_envasado
/costos-sku                → consulta vista_costo_sku
```

## Parámetros estándar (lote 540 L, 4 lotes/mes)

- Mano de obra: $300.000/lote (retiros tuyo + socio).
- Servicios variables (agua/luz/gas): $185.000/lote.
- Rendimiento: **18 barriles de 30 L por fermentador** (540 L). Una **IPA** da
  **17** (510 L), porque el lúpulo del dry-hopping absorbe cerveza. Confirmado
  por el productor el 2026-12-07.

  Hasta el 2026-12-07 esto era `merma_porcentaje = 5`, que daba 513 L
  envasables — ni los 540 reales ni los 510 de una IPA. Sobreestimaba el costo
  por litro un 5,3%: $2.008 de más en cada barril de Cream Ale. El productor
  cuenta barriles y no sabe de porcentajes, así que el porcentaje era una
  traducción que nadie verificaba. Lo cambió `scripts/migrate_barriles_por_lote.py`.

  **La merma de envasado es de cada salida, no de la receta.** El lote de
  Witbier dio sus **18 barriles**, como cualquier cerveza que no sea IPA: 17 se
  despacharon como barril y **uno se mandó a enlatar**, y ese rindió 52 latas de
  470 cc = 24,44 L, o sea un 18,5% perdido en la línea. La pérdida es del
  envasado, no del fermentador, y por eso no va en `recetas`: vive en
  `sku.unidades_por_barril` como estándar del formato (52 latas por barril,
  confirmado por la factura 968 de Rubén Bustamante).

  **Los $650 de la maquila incluyen la lata**, en una sola línea. Por eso no hay
  compras de latas en `facturas-compras/` y no falta ninguna: cargar una lata
  aparte contaría el envase dos veces.

Editables por receta.

## Lo que NO hace esta capa

- No descuenta inventario al producir.
- No registra órdenes de producción.
- No prorratea costos fijos / overhead (capa C).
- No procesa DTEs recibidos (sub-proyecto aparte).
