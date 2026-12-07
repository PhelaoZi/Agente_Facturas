#!/usr/bin/env python3
"""
migrate_sku_lata.py — Zigurat ERP

Agrega el formato lata de 470 cc y el SKU de Witbier en lata, y le enseña a
`vista_costo_sku` que un barril enlatado no rinde 30 litros de producto.
Idempotente.

POR QUE EXISTE
--------------
Christian mandó a enlatar **un barril de 30 L de Witbier** y salieron **52
latas** de 470 cc (factura 968 de Rubén Bustamante, "Servicio Enlatado", 52
unidades a $650 netos; confirmado por él el 2026-12-07).

52 × 470 cc = 24,44 L. O sea que **de los 30 litros que entraron a la línea,
5,56 se perdieron: un 18,5%**. La vista calculaba el costo del líquido como
`capacidad_ml / 1000 × costo_por_litro`, que para una lata de 470 cc daba $647
cuando el costo real del líquido es $795. Subestimaba la lata un 11%.

La merma del envasado no es de la receta: el MISMO lote dio sus 18 barriles
—como toda cerveza que no sea IPA— y 17 de ellos se despacharon sin perder una
gota. La pérdida es de la línea de enlatado. Por eso el dato va en el SKU y no
en `recetas`.

QUE CUBREN LOS $650
-------------------
**El servicio incluye la lata** (confirmado por Christian el 2026-12-07). Por eso
no hay ninguna compra de latas en los XML de `facturas-compras/` y no falta
ninguna: Rubén cobra el envase junto con el trabajo, en una sola línea. El costo
del formato queda completo con ese único insumo, y agregarle una lata aparte
sería contar el envase dos veces.

Cuando exista `lote_salidas` (ver docs/superpowers/plans/), la merma real de
cada corrida va ahí y `unidades_por_barril` queda como el estándar esperado.
"""
import os
import sys
from pathlib import Path

try:
    import psycopg2
except ImportError:
    print("ERROR: Falta psycopg2. Instala con: pip install psycopg2-binary")
    sys.exit(1)


def _load_env():
    env_file = Path(__file__).parent.parent / ".env"
    if env_file.exists():
        with open(env_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

DB_CONFIG = {
    "host":     os.environ.get("DB_HOST", "localhost"),
    "port":     int(os.environ.get("DB_PORT", 5432)),
    "dbname":   os.environ.get("DB_NAME", "dte_facturas_chile"),
    "user":     os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", ""),
}

# Factura 968, Rubén Bustamante Ferrer, 2026-12-03: 52 unidades a $650 netos.
LATAS_POR_BARRIL = 52
PRECIO_ENLATADO = 650
# El precio cubre el trabajo Y la lata: Rubén los cobra en una sola línea.
NOMBRE_ENLATADO = "Enlatado (servicio + lata)"
CAPACIDAD_LATA_ML = 470

ESQUEMA = [
    # 1. Cuántas unidades vendibles sale de UN barril en este formato. NULL =
    #    usar la capacidad nominal, que es lo correcto para barriles y botellas.
    """
    ALTER TABLE sku
    ADD COLUMN IF NOT EXISTS unidades_por_barril SMALLINT
    """,
    """
    ALTER TABLE sku DROP CONSTRAINT IF EXISTS chk_unidades_por_barril
    """,
    """
    ALTER TABLE sku ADD CONSTRAINT chk_unidades_por_barril
    CHECK (unidades_por_barril IS NULL OR unidades_por_barril > 0)
    """,
    # 2. El servicio de maquila es un costo por unidad envasada y pertenece al
    #    BOM de envasado, pero no es malta ni envase: necesita su categoría.
    """
    ALTER TABLE maestro_insumos DROP CONSTRAINT IF EXISTS chk_categoria_insumo
    """,
    """
    ALTER TABLE maestro_insumos ADD CONSTRAINT chk_categoria_insumo
    CHECK (categoria IN ('malta','lupulo','levadura','adjunto','clarificante',
                         'envase','tapa','etiqueta','caja','limpieza','servicio'))
    """,
    # 3. La vista: con unidades_por_barril se reparte el costo de UN barril
    #    entre las unidades que de verdad salieron. Sin ella, nada cambia.
    """
    CREATE OR REPLACE VIEW vista_costo_sku AS
    WITH
    costo_liquido AS (
        SELECT r.id AS receta_id,
               r.barriles_por_lote,
               (r.barriles_por_lote * 30)::numeric AS litros_envasables,
               (SUM(rd.cantidad_requerida * mi.precio_neto_unitario)
                + r.costo_mano_obra_lote
                + r.costo_servicios_lote) AS costo_lote_total
        FROM recetas r
        JOIN receta_detalle rd ON rd.receta_id = r.id
        JOIN maestro_insumos mi ON mi.id = rd.insumo_id
        GROUP BY r.id
    ),
    costo_envase AS (
        SELECT se.sku_id,
               SUM(se.cantidad * mi.precio_neto_unitario) AS costo_envasado_unitario
        FROM sku_envasado se
        JOIN maestro_insumos mi ON mi.id = se.insumo_id
        GROUP BY se.sku_id
    ),
    liquido_unitario AS (
        SELECT s.id AS sku_id,
               CASE
                 WHEN s.unidades_por_barril IS NOT NULL THEN
                   cl.costo_lote_total / cl.barriles_por_lote / s.unidades_por_barril
                 ELSE
                   cl.costo_lote_total / cl.litros_envasables * (f.capacidad_ml/1000.0)
               END AS costo_liquido_unitario
        FROM sku s
        JOIN formatos f       ON f.id = s.formato_id
        JOIN costo_liquido cl ON cl.receta_id = s.receta_id
    )
    SELECT s.id AS sku_id,
           s.codigo,
           s.nombre,
           r.nombre_cerveza,
           f.nombre AS formato,
           lu.costo_liquido_unitario,
           COALESCE(ce.costo_envasado_unitario, 0) AS costo_envasado_unitario,
           (lu.costo_liquido_unitario + COALESCE(ce.costo_envasado_unitario, 0))
               AS costo_total_unitario
    FROM sku s
    JOIN recetas r          ON r.id = s.receta_id
    JOIN formatos f         ON f.id = s.formato_id
    JOIN liquido_unitario lu ON lu.sku_id = s.id
    LEFT JOIN costo_envase ce ON ce.sku_id = s.id
    WHERE s.activo
    """,
]


def main():
    print("=" * 66)
    print("migrate_sku_lata — lata de 470 cc y Witbier enlatada")
    print("=" * 66)
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn:
            cur = conn.cursor()
            for sql in ESQUEMA:
                cur.execute(sql)

            # Formato
            cur.execute("""
                INSERT INTO formatos (nombre, capacidad_ml, retornable)
                VALUES (%s, %s, FALSE)
                ON CONFLICT (nombre) DO UPDATE SET capacidad_ml = EXCLUDED.capacidad_ml
                RETURNING id
            """, (f"Lata {CAPACIDAD_LATA_ML}ml", CAPACIDAD_LATA_ML))
            formato_id = cur.fetchone()[0]
            print(f"\n  formato  Lata {CAPACIDAD_LATA_ML}ml  (id={formato_id})")

            # El servicio de maquila, con su precio documentado
            # Renombre idempotente: la primera versión lo cargó como
            # "Servicio de enlatado", que se lee como si la lata fuera aparte.
            cur.execute("""
                UPDATE maestro_insumos SET nombre = %s
                WHERE nombre = 'Servicio de enlatado'
                  AND NOT EXISTS (SELECT 1 FROM maestro_insumos m2 WHERE m2.nombre = %s)
            """, (NOMBRE_ENLATADO, NOMBRE_ENLATADO))
            cur.execute("""
                INSERT INTO maestro_insumos
                    (nombre, unidad, precio_neto_unitario, categoria, activo, precio_fecha_dte)
                VALUES (%s, 'un', %s, 'servicio', TRUE, %s)
                ON CONFLICT (nombre) DO UPDATE SET
                    precio_neto_unitario = EXCLUDED.precio_neto_unitario,
                    precio_fecha_dte     = EXCLUDED.precio_fecha_dte,
                    actualizado_el       = NOW()
                RETURNING id
            """, (NOMBRE_ENLATADO, PRECIO_ENLATADO, "2026-12-03"))
            insumo_id = cur.fetchone()[0]
            print(f"  insumo   {NOMBRE_ENLATADO}  ${PRECIO_ENLATADO}/lata  (factura 968, 2026-12-03)")

            cur.execute("SELECT id FROM recetas WHERE nombre_cerveza = 'Witbier'")
            fila = cur.fetchone()
            if fila is None:
                print("\nERROR: no existe la receta 'Witbier'.")
                sys.exit(1)
            receta_id = fila[0]

            cur.execute("""
                INSERT INTO sku (receta_id, formato_id, codigo, nombre,
                                 unidades_caja, unidades_por_barril, activo)
                VALUES (%s, %s, %s, %s, NULL, %s, TRUE)
                ON CONFLICT (codigo) DO UPDATE SET
                    unidades_por_barril = EXCLUDED.unidades_por_barril,
                    activo              = TRUE
                RETURNING id
            """, (receta_id, formato_id, "WITBIER-LATA-470",
                  f"Witbier Lata {CAPACIDAD_LATA_ML}ml", LATAS_POR_BARRIL))
            sku_id = cur.fetchone()[0]
            print(f"  sku      WITBIER-LATA-470  {LATAS_POR_BARRIL} latas por barril  (id={sku_id})")

            cur.execute("""
                INSERT INTO sku_envasado (sku_id, insumo_id, cantidad)
                VALUES (%s, %s, 1)
                ON CONFLICT (sku_id, insumo_id) DO UPDATE SET cantidad = 1
            """, (sku_id, insumo_id))

            # La Witbier se vende en barril desde nov-2026 (210 L ese mes) y no
            # tenía SKU: sin él no hay costo de su formato principal. Barril de
            # acero retornable, así que no lleva BOM de envasado, igual que los
            # otros cinco.
            cur.execute("SELECT id FROM formatos WHERE nombre = 'Barril 30L acero'")
            fila = cur.fetchone()
            if fila is not None:
                cur.execute("""
                    INSERT INTO sku (receta_id, formato_id, codigo, nombre,
                                     unidades_caja, unidades_por_barril, activo)
                    VALUES (%s, %s, %s, %s, NULL, NULL, TRUE)
                    ON CONFLICT (codigo) DO UPDATE SET activo = TRUE
                """, (receta_id, fila[0], "WITBIER-BARRIL-ACERO",
                      "Witbier Barril 30L acero"))
                print("  sku      WITBIER-BARRIL-ACERO  (capacidad nominal, sin merma de línea)")

            cur.execute("""
                SELECT codigo, ROUND(costo_liquido_unitario) , ROUND(costo_envasado_unitario),
                       ROUND(costo_total_unitario)
                FROM vista_costo_sku WHERE codigo = 'WITBIER-LATA-470'
            """)
            codigo, liq, env, tot = cur.fetchone()
            print(f"\n  {codigo}:  líquido ${liq}  + envasado ${env}  = ${tot}")
            print(f"  Merma de la línea: 30 L entraron, {LATAS_POR_BARRIL} × "
                  f"{CAPACIDAD_LATA_ML} cc = "
                  f"{LATAS_POR_BARRIL * CAPACIDAD_LATA_ML / 1000:.2f} L salieron "
                  f"({(1 - LATAS_POR_BARRIL * CAPACIDAD_LATA_ML / 30000) * 100:.1f}%)")
            print("\n  Los $650 cubren el servicio Y la lata, así que el costo del formato")
            print("  está completo: no va una lata aparte.")

        print("\nListo.")
    except psycopg2.Error as e:
        print(f"\nERROR: {e}")
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
