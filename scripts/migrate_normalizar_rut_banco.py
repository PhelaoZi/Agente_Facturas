#!/usr/bin/env python3
"""
migrate_normalizar_rut_banco.py - Zigurat ERP

Normaliza `movimientos_banco.rut_emisor` al formato canonico con guion
('77220069-2'), que es el que la regla del proyecto ya declaraba y el que usa
`ventas.rut_cliente`.

CONTEXTO
--------
La tabla convive con las dos formas: 645 filas sin guion ('772200692'), 85 con
digito verificador K pegado ('12025989K') y 378 ya con guion (medido el
2026-11-30). El mismo RUT aparece de las dos maneras en 33 casos.

No es cosmetica: `conciliar_banco.normalizar_rut` solo quitaba puntos, asi que
un abono guardado sin guion no podia calzar con ningun cliente. Eran 318 abonos
sin conciliar por $47,7 millones que el conciliador descartaba como
"transferencia sin facturas pendientes" sin siquiera mirar los montos.

El conciliador ahora normaliza al leer (asi funciona aunque entre una fila
sucia), pero el dato igual debe quedar limpio: la columna se consulta a mano, el
dashboard la muestra y `import_transferencias` desduplica comparando RUTs.

La regla es "el ultimo caracter es el digito verificador". Se verifico contra
`clientes`: de los 90 RUTs distintos que cambian, 53 calzan con un cliente
conocido una vez normalizados, y ninguno queda con una forma imposible.

Es idempotente: el WHERE exige que el valor actual sea distinto del normalizado.

USO
---
    python scripts/migrate_normalizar_rut_banco.py --dry-run
    python scripts/migrate_normalizar_rut_banco.py
    python scripts/migrate_normalizar_rut_banco.py --revert logs/normalizar_rut_banco_<ts>.json
"""

import json
import os
import sys
from datetime import datetime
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

LOGS_DIR = Path(__file__).parent.parent / "logs"

# El mismo criterio que scripts/conciliar_banco.normalizar_rut, en SQL:
# sin puntos, sin guion, en mayusculas, y el ultimo caracter es el verificador.
RUT_LIMPIO = "upper(replace(replace(rut_emisor, '.', ''), '-', ''))"
RUT_NORMALIZADO = (f"left({RUT_LIMPIO}, length({RUT_LIMPIO}) - 1)"
                   f" || '-' || right({RUT_LIMPIO}, 1)")

SELECT_AFECTADAS = f"""
    SELECT id, rut_emisor AS rut_viejo, {RUT_NORMALIZADO} AS rut_nuevo
    FROM movimientos_banco
    WHERE rut_emisor IS NOT NULL
      AND length({RUT_LIMPIO}) >= 2
      AND rut_emisor <> {RUT_NORMALIZADO}
    ORDER BY id
"""

UPDATE_RUTS = f"""
    UPDATE movimientos_banco
    SET rut_emisor = {RUT_NORMALIZADO}
    WHERE rut_emisor IS NOT NULL
      AND length({RUT_LIMPIO}) >= 2
      AND rut_emisor <> {RUT_NORMALIZADO}
"""

# RUTs demasiado cortos para partirlos: se reportan, no se tocan.
SELECT_SOSPECHOSOS = f"""
    SELECT id, rut_emisor, nombre_emisor
    FROM movimientos_banco
    WHERE rut_emisor IS NOT NULL
      AND length({RUT_LIMPIO}) < 2
    ORDER BY id
"""


def obtener_afectadas(cur):
    cur.execute(SELECT_AFECTADAS)
    return cur.fetchall()


def guardar_snapshot(afectadas):
    """Guarda JSON reversible con el valor anterior de cada fila."""
    LOGS_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta = LOGS_DIR / f"normalizar_rut_banco_{ts}.json"
    payload = [{"id": r["id"], "rut_viejo": r["rut_viejo"]} for r in afectadas]
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return ruta


def revertir(cur, ruta_snapshot):
    """Deshace: devuelve a cada fila del snapshot su rut_emisor original."""
    with open(ruta_snapshot, encoding="utf-8") as f:
        filas = json.load(f)
    for fila in filas:
        cur.execute("UPDATE movimientos_banco SET rut_emisor = %s WHERE id = %s",
                    (fila["rut_viejo"], fila["id"]))
    return len(filas)


def mostrar_preview(afectadas):
    print(f"  Movimientos a normalizar: {len(afectadas)}")
    if not afectadas:
        return
    muestra = {}
    for r in afectadas:
        muestra.setdefault(r["rut_viejo"], r["rut_nuevo"])
    print(f"  RUTs distintos afectados:  {len(muestra)}")
    print()
    print(f"  {'Antes':<14} -> {'Despues':<14}")
    print(f"  {'-' * 14}    {'-' * 14}")
    for viejo, nuevo in list(muestra.items())[:15]:
        print(f"  {viejo:<14} -> {nuevo:<14}")
    if len(muestra) > 15:
        print(f"  ... y {len(muestra) - 15} RUT(s) mas")


def reportar_sospechosos(cur):
    """RUTs que no se pueden partir (1 caracter o vacio tras limpiar)."""
    cur.execute(SELECT_SOSPECHOSOS)
    filas = cur.fetchall()
    if not filas:
        return
    print()
    print(f"  [!] {len(filas)} movimiento(s) con rut_emisor impartible "
          f"(revisar a mano, no se tocaron):")
    for f in filas:
        print(f"      id {f['id']}  '{f['rut_emisor']}'  {f['nombre_emisor']}")


def main():
    dry_run = "--dry-run" in sys.argv
    revert_idx = sys.argv.index("--revert") if "--revert" in sys.argv else None

    print("=" * 70)
    print("ZIGURAT ERP - Normalizar rut_emisor en movimientos_banco")
    print("=" * 70)

    try:
        conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
    except psycopg2.OperationalError as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    try:
        if revert_idx is not None:
            ruta = sys.argv[revert_idx + 1]
            with conn:
                with conn.cursor() as cur:
                    n = revertir(cur, ruta)
            print(f"  Revertidos {n} movimientos desde {ruta}")
            return

        with conn.cursor() as cur:
            afectadas = obtener_afectadas(cur)

        mostrar_preview(afectadas)

        if not afectadas:
            print("\n  Todos los RUTs ya estan en formato canonico.")
            with conn.cursor() as cur:
                reportar_sospechosos(cur)
            return

        if dry_run:
            print("\n  [DRY-RUN] No se escribio nada. Quita --dry-run para aplicar.")
            with conn.cursor() as cur:
                reportar_sospechosos(cur)
            return

        ruta_snapshot = guardar_snapshot(afectadas)
        print(f"\n  Snapshot reversible guardado en: {ruta_snapshot}")

        with conn:
            with conn.cursor() as cur:
                cur.execute(UPDATE_RUTS)
                tocadas = cur.rowcount

        with conn.cursor() as cur:
            restantes = len(obtener_afectadas(cur))
            print(f"\n  Movimientos normalizados: {tocadas}")
            print(f"  Sin normalizar aun:       {restantes}")
            if restantes == 0:
                print("  [OK] rut_emisor quedo en formato canonico '12345678-9'.")
            reportar_sospechosos(cur)

    finally:
        conn.close()


if __name__ == "__main__":
    main()
