"""Crea las tablas locales para estimar cobros y anotar el saldo observado."""

from contextlib import closing

from app.dashboard import get_conn


DDL = """
CREATE TABLE IF NOT EXISTS caja_plan_cobro (
    tipo_documento integer NOT NULL DEFAULT 33,
    folio integer NOT NULL CHECK (folio > 0),
    nivel text NOT NULL CHECK (nivel IN ('alta','media','baja','revisar')),
    semana date NOT NULL CHECK (extract(isodow FROM semana) = 1),
    fecha_cobro date CHECK (fecha_cobro BETWEEN semana AND semana + 6),
    PRIMARY KEY (tipo_documento, folio)
);
CREATE TABLE IF NOT EXISTS caja_saldo_observado (
    id integer PRIMARY KEY CHECK (id = 1),
    monto bigint NOT NULL,
    fecha date NOT NULL
);
"""

# La versión original tenía `folio` como PK a secas, pero la PK de `ventas` es
# (tipo_documento, folio): el folio solo no identifica un documento. Hoy no
# rompe porque todo filtra tipo 33, pero con una boleta del mismo folio el plan
# de cobro quedaría ambiguo. La FK además borra el plan si la venta desaparece.
UPGRADE = """
ALTER TABLE caja_plan_cobro ADD COLUMN IF NOT EXISTS tipo_documento integer NOT NULL DEFAULT 33;

DO $$ BEGIN
    IF (SELECT count(*) FROM pg_constraint c
        WHERE c.conrelid = 'caja_plan_cobro'::regclass AND c.contype = 'p'
          AND array_length(c.conkey, 1) = 1) = 1 THEN
        ALTER TABLE caja_plan_cobro DROP CONSTRAINT caja_plan_cobro_pkey;
        ALTER TABLE caja_plan_cobro ADD PRIMARY KEY (tipo_documento, folio);
    END IF;
END $$;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'caja_plan_cobro_venta_fkey') THEN
        DELETE FROM caja_plan_cobro p WHERE NOT EXISTS (
            SELECT 1 FROM ventas v
            WHERE v.tipo_documento = p.tipo_documento AND v.folio = p.folio);
        ALTER TABLE caja_plan_cobro ADD CONSTRAINT caja_plan_cobro_venta_fkey
            FOREIGN KEY (tipo_documento, folio)
            REFERENCES ventas (tipo_documento, folio) ON DELETE CASCADE;
    END IF;
END $$;
"""


def main():
    with closing(get_conn()) as conn, conn, conn.cursor() as cur:
        cur.execute(DDL)
        cur.execute(UPGRADE)
    print("Tablas de Caja listas.")


if __name__ == "__main__":
    main()
