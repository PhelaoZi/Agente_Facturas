#!/usr/bin/env python3
"""
migrate_barriles_por_lote.py — Zigurat ERP

Reemplaza `recetas.merma_porcentaje` por `recetas.barriles_por_lote` y
recalcula `vista_costo_sku` sobre el dato nuevo. Idempotente.

POR QUE EXISTE
--------------
El rendimiento del fermentador no es un porcentaje de merma: es un número de
barriles, y el productor lo sabe sin dudar. De un fermentador salen **18
barriles de 30 L** (540 L). De una **IPA** salen **17** (510 L), porque el
lúpulo del dry-hopping absorbe cerveza (confirmado por el productor el
2026-12-07).

El modelo anterior guardaba `merma_porcentaje = 5` y calculaba
`540 × 0,95 = 513 L envasables`, que no corresponde a ningún caso real: ni a
los 540 de una cerveza normal ni a los 510 de una IPA. Eso sobreestimaba el
costo por litro un 5,3% en las cinco recetas que tenían 5%, o sea $2.008 de
más en cada barril de Cream Ale. La Witbier, con 0%, era la única correcta —
por accidente.

Ninguna de las seis recetas cargadas es una IPA, así que todas quedan en 18.
La Black IPA ("In My Darkest Hours") no se produce desde ago-2025 y no tiene
receta; cuando se cargue va con 17. Paint it Black es una Imperial Stout con
frambuesa y vainilla: sus 500 g de Magnum son amargor de cocción, no
dry-hopping, así que son 18 barriles.

No se toca `litros_lote_estandar`: sigue siendo el volumen del lote (540 L).
Lo que cambia es cómo se calculan los litros ENVASABLES.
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

LITROS_POR_BARRIL = 30
BARRILES_NORMAL = 18
BARRILES_IPA = 17

# Recetas que son IPA y por lo tanto rinden 17 barriles. Vacío hoy: ninguna de
# las seis cargadas lo es. Se agrega el nombre exacto de `recetas` al cargar una.
RECETAS_IPA = set()

PASOS = [
    # 1. Columna nueva, con el default del caso normal.
    """
    ALTER TABLE recetas
    ADD COLUMN IF NOT EXISTS barriles_por_lote SMALLINT NOT NULL DEFAULT 18
    """,
    # 2. Rango de cordura. Un fermentador no da 3 ni 40 barriles; si alguien
    #    escribe eso, es un error de tecleo y conviene que falle al escribir.
    """
    ALTER TABLE recetas DROP CONSTRAINT IF EXISTS chk_barriles_por_lote
    """,
    """
    ALTER TABLE recetas ADD CONSTRAINT chk_barriles_por_lote
    CHECK (barriles_por_lote BETWEEN 10 AND 20)
    """,
    # 3. La vista pasa a usar barriles × 30 en vez del porcentaje de merma.
    """
    CREATE OR REPLACE VIEW vista_costo_sku AS
    WITH
    costo_liquido AS (
        SELECT r.id AS receta_id,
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
    )
    SELECT s.id AS sku_id,
           s.codigo,
           s.nombre,
           r.nombre_cerveza,
           f.nombre AS formato,
           cl.costo_lote_total / cl.litros_envasables * (f.capacidad_ml/1000.0) AS costo_liquido_unitario,
           COALESCE(ce.costo_envasado_unitario, 0) AS costo_envasado_unitario,
           (cl.costo_lote_total / cl.litros_envasables * (f.capacidad_ml/1000.0)
            + COALESCE(ce.costo_envasado_unitario, 0)) AS costo_total_unitario
    FROM sku s
    JOIN recetas r        ON r.id = s.receta_id
    JOIN formatos f       ON f.id = s.formato_id
    JOIN costo_liquido cl ON cl.receta_id = s.receta_id
    LEFT JOIN costo_envase ce ON ce.sku_id = s.id
    WHERE s.activo
    """,
]


def main():
    print("=" * 66)
    print("migrate_barriles_por_lote — rendimiento en barriles, no en merma")
    print("=" * 66)
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn:
            cur = conn.cursor()

            # Deja el valor viejo en el log antes de borrar la columna: son seis
            # filas, pero si alguien necesita saber qué decía, acá queda.
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_name='recetas' AND column_name='merma_porcentaje'
            """)
            tenia_merma = cur.fetchone() is not None
            if tenia_merma:
                cur.execute("""
                    SELECT nombre_cerveza, litros_lote_estandar, merma_porcentaje
                    FROM recetas ORDER BY nombre_cerveza
                """)
                print("\nValores que tenía merma_porcentaje (quedan solo en este log):")
                for nombre, litros, merma in cur.fetchall():
                    print(f"  {nombre:<22} {litros} L  merma {merma}%")

            for sql in PASOS:
                cur.execute(sql)

            # Las IPA a 17; el resto se queda con el default 18.
            for nombre in sorted(RECETAS_IPA):
                cur.execute(
                    "UPDATE recetas SET barriles_por_lote = %s WHERE nombre_cerveza = %s",
                    (BARRILES_IPA, nombre))
                if not cur.rowcount:
                    print(f"  ATENCIÓN: no existe la receta '{nombre}' de RECETAS_IPA")

            # La columna vieja se va: dejarla significa que el próximo que lea la
            # tabla ve 5% y le cree. Un dato derivado y equivocado es peor que
            # ninguno. Va al final, cuando la vista ya no la usa.
            cur.execute("ALTER TABLE recetas DROP CONSTRAINT IF EXISTS chk_merma")
            cur.execute("ALTER TABLE recetas DROP COLUMN IF EXISTS merma_porcentaje")

            cur.execute("""
                SELECT nombre_cerveza, litros_lote_estandar, barriles_por_lote,
                       barriles_por_lote * 30 AS envasables
                FROM recetas ORDER BY nombre_cerveza
            """)
            print("\nRendimiento después de la migración:")
            print(f"  {'receta':<22} {'lote':>6} {'barriles':>9} {'envasables':>11}")
            for nombre, litros, barriles, envasables in cur.fetchall():
                print(f"  {nombre:<22} {litros:>4} L {barriles:>9} {envasables:>9} L")

        print("\nListo. vista_costo_sku recalculada sobre barriles_por_lote × 30.")
    except psycopg2.Error as e:
        print(f"\nERROR: {e}")
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
