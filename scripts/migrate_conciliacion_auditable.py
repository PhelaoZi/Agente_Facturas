#!/usr/bin/env python3
"""
migrate_conciliacion_auditable.py - Zigurat ERP

Agrega a `conciliaciones` las tres columnas con que el conciliador deja escrito
COMO decidio cada calce:

    rut_pagador   quien transfirio (puede no ser el RUT de la factura)
    metodo_calce  'rut_propio' | 'grupo_empresas'
    desempate     'patron_pago' | 'fifo' | NULL (no habia nada que desempatar)

CONTEXTO
--------
Desde el 2026-11-30 el conciliador puede calzar un abono con la factura de una
empresa hermana (A&C e Inversiones se pagan facturas cruzadas) y, cuando varias
facturas calzan por el mismo monto, elige por el patron de pago del cliente en
vez de por antiguedad.

Las dos decisiones son correctas pero no son obvias mirando la fila: sin estas
columnas, una `fecha_pago` puesta por un calce cruzado es indistinguible de una
puesta por un calce directo, y no hay forma de revisar despues si la heuristica
acerto. Son evidencia de la decision, no datos de negocio.

Las filas viejas quedan en NULL a proposito: no sabemos como se decidieron y
rellenarlas con un valor inventado seria peor que dejarlas vacias.

Es idempotente: `ADD COLUMN IF NOT EXISTS`.

USO
---
    python scripts/migrate_conciliacion_auditable.py --dry-run
    python scripts/migrate_conciliacion_auditable.py
"""

import os
import sys
from pathlib import Path

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    print("ERROR: Falta psycopg2.")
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

COLUMNAS = {
    "rut_pagador":  "VARCHAR(20)",
    "metodo_calce": "VARCHAR(30)",
    "desempate":    "VARCHAR(30)",
}

SELECT_EXISTENTES = """
    SELECT column_name
    FROM information_schema.columns
    WHERE table_name = 'conciliaciones'
"""


def columnas_faltantes(cur):
    cur.execute(SELECT_EXISTENTES)
    actuales = {r["column_name"] for r in cur.fetchall()}
    return {c: t for c, t in COLUMNAS.items() if c not in actuales}


def agregar_columnas(cur, faltantes):
    for columna, tipo in faltantes.items():
        cur.execute(
            f"ALTER TABLE conciliaciones ADD COLUMN IF NOT EXISTS {columna} {tipo}")


def main():
    dry_run = "--dry-run" in sys.argv

    print("=" * 70)
    print("ZIGURAT ERP - Columnas de auditoria en conciliaciones")
    print("=" * 70)

    try:
        conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
    except psycopg2.OperationalError as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            faltantes = columnas_faltantes(cur)

        if not faltantes:
            print("\n  Las tres columnas ya existen. Nada que hacer.")
            return

        print(f"\n  Columnas a agregar: {', '.join(faltantes)}")

        if dry_run:
            print("\n  [DRY-RUN] No se escribio nada.")
            return

        with conn:
            with conn.cursor() as cur:
                agregar_columnas(cur, faltantes)

        with conn.cursor() as cur:
            restantes = columnas_faltantes(cur)
        if restantes:
            print(f"\n  [!] Quedaron sin crear: {', '.join(restantes)}")
        else:
            print("\n  [OK] conciliaciones ya registra como se decidio cada calce.")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
