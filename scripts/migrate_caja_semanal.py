"""Crea las tablas locales para estimar cobros y anotar el saldo observado."""

from contextlib import closing

from app.dashboard import get_conn


DDL = """
CREATE TABLE IF NOT EXISTS caja_plan_cobro (
    folio integer PRIMARY KEY CHECK (folio > 0),
    nivel text NOT NULL CHECK (nivel IN ('alta','media','baja','revisar')),
    semana date NOT NULL CHECK (extract(isodow FROM semana) = 1),
    fecha_cobro date CHECK (fecha_cobro BETWEEN semana AND semana + 6)
);
CREATE TABLE IF NOT EXISTS caja_saldo_observado (
    id integer PRIMARY KEY CHECK (id = 1),
    monto bigint NOT NULL,
    fecha date NOT NULL
);
"""


def main():
    with closing(get_conn()) as conn, conn, conn.cursor() as cur:
        cur.execute(DDL)
    print("Tablas de Caja listas.")


if __name__ == "__main__":
    main()
