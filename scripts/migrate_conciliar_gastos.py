#!/usr/bin/env python3
"""
migrate_conciliar_gastos.py - Zigurat ERP

Prepara `cuentas_por_pagar` para cruzarse con los cargos del banco.

Agrega dos columnas, las dos opcionales:

- `rut_proveedor`: el RUT a quien se le paga. El banco siempre lo trae en la
  glosa del cargo ("Transf. A 77755083-7 Bucares"), así que con el RUT guardado
  el calce es exacto en vez de aproximado. Sin él hay que calzar por monto, que
  funciona pero obliga a confirmar cada vez.
- `movimiento_banco_id`: qué cargo pagó ese gasto. Es la evidencia, igual que
  `conciliaciones` lo es para las facturas: `pagado`/`fecha_pago` siguen siendo
  la verdad y esto dice de dónde salió.

Idempotente: se puede correr de nuevo sin tocar nada.

    python -m scripts.migrate_conciliar_gastos
"""
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.dashboard import get_conn  # noqa: E402

DDL = """
ALTER TABLE cuentas_por_pagar
    ADD COLUMN IF NOT EXISTS rut_proveedor varchar(12);

ALTER TABLE cuentas_por_pagar
    ADD COLUMN IF NOT EXISTS movimiento_banco_id integer;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'cuentas_por_pagar_movimiento_fkey') THEN
        ALTER TABLE cuentas_por_pagar
            ADD CONSTRAINT cuentas_por_pagar_movimiento_fkey
            FOREIGN KEY (movimiento_banco_id) REFERENCES movimientos_banco (id)
            ON DELETE SET NULL;
    END IF;
END $$;

-- Un mismo cargo no puede figurar como el pago de dos gastos distintos.
CREATE UNIQUE INDEX IF NOT EXISTS uq_cuentas_por_pagar_movimiento
    ON cuentas_por_pagar (movimiento_banco_id)
    WHERE movimiento_banco_id IS NOT NULL;
"""


def main():
    with closing(get_conn()) as conn, conn, conn.cursor() as cur:
        cur.execute(DDL)
        cur.execute("""
            SELECT count(*) FILTER (WHERE rut_proveedor IS NOT NULL) AS con_rut,
                   count(*) AS total
            FROM cuentas_por_pagar
        """)
        fila = cur.fetchone()
    print("Columnas listas en cuentas_por_pagar.")
    print(f"  Gastos con RUT de proveedor: {fila['con_rut']} de {fila['total']}")
    print("  El RUT se va llenando solo: cada calce confirmado lo guarda.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
