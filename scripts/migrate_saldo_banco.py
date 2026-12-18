#!/usr/bin/env python3
"""
migrate_saldo_banco.py - Zigurat ERP

Crea la tabla `saldo_banco`: el saldo de la cuenta tal como lo informa el Itaú
en la casilla "Saldo Total" de la cartola, una fila por cartola descargada.

POR QUE EXISTE
--------------
Hasta el 2026-12-14 el saldo se deducía de `movimientos_banco.saldo_diario`,
tomando "el último movimiento" por fecha e id. Dentro de un mismo día el banco
lista los movimientos del más nuevo al más viejo y el importador los insertaba
en ese orden, así que "el último id" era el movimiento MÁS VIEJO del día: la
pantalla de Caja, el flujo y el teléfono mostraban un saldo equivocado
($823.094 cuando el banco decía $813.094; el 10-12, $940.880 contra $862.410).

El saldo no se deduce: se copia del banco. Idempotente.
"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.dashboard import get_conn  # noqa: E402

SQL = """
CREATE TABLE IF NOT EXISTS saldo_banco (
    id                SERIAL PRIMARY KEY,
    consultado_en     TIMESTAMP NOT NULL UNIQUE,   -- fecha y hora impresas en la cartola
    saldo_total       BIGINT NOT NULL,             -- casilla "Saldo Total"
    saldo_disponible  BIGINT NOT NULL,             -- casilla "Saldo disponible"
    archivo           TEXT,
    cargado_en        TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main():
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(SQL)
        print("OK: tabla saldo_banco lista.")
        return 0
    except Exception as e:  # se informa y se sale con error, sin tragarlo
        print(f"ERROR creando saldo_banco: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
