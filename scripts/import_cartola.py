#!/usr/bin/env python3
"""
import_cartola.py - Zigurat ERP

Carga la cartola del Itaú ("Consulta Saldos y últimos movimientos") a
`movimientos_banco`: los cargos, los abonos y el saldo de la cuenta.

POR QUE EXISTE
--------------
`import_transferencias.py` solo trae las transferencias RECIBIDAS. Todo lo
demás —los pagos a proveedores, las compras con tarjeta, los retiros— entraba
a mano, y el saldo con que la sección Caja proyecta la quincena salía de esas
cargas manuales. Este script hace lo mismo por consola y sin inventar nada.

QUE NO HACE
-----------
No concilia: eso es `conciliar_banco.py`, con su confirmación aparte. Acá solo
se registra lo que dice el banco.

USO
---
    python scripts/import_cartola.py "C:/.../Saldo_y_movimientos.xls"
    python scripts/import_cartola.py archivo.xls --simular
"""
import argparse
import re
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

try:
    import xlrd
except ImportError:
    print("ERROR: falta xlrd (pip install -r requirements.txt)")
    sys.exit(1)

from app.dashboard import get_conn  # noqa: E402

EPOCA = datetime(1899, 12, 30)      # el Itaú exporta la fecha como serial de Excel
PATRON_RUT = re.compile(r"TRANSF\.\s*DE\s*([\dKk\-]+)", re.I)
ORIGEN = "Cartola Itaú"


def limpiar(valor):
    """Quita los acentos rotos del latin-1 del portal y los espacios de más."""
    texto = unicodedata.normalize("NFKD", str(valor))
    return " ".join(texto.replace("\ufffd", "").split()).strip()


def normalizar_rut(crudo):
    """Al formato canónico del proyecto: 77126823-4."""
    s = str(crudo or "").strip().upper().replace(".", "").replace("-", "")
    if not s or not s[:-1].isdigit():
        return None
    return f"{int(s[:-1])}-{s[-1]}"


def _entero(valor):
    if valor in ("", None):
        return 0
    try:
        return int(float(valor))
    except (TypeError, ValueError):
        return 0


def leer(ruta):
    """Movimientos de la cartola, de la más antigua a la más nueva."""
    hoja = xlrd.open_workbook(ruta).sheet_by_index(0)
    inicio = next((i for i in range(hoja.nrows)
                   if limpiar(hoja.cell_value(i, 0)).lower() == "fecha"
                   and "movimiento" in limpiar(hoja.cell_value(i, 3)).lower()), None)
    if inicio is None:
        raise ValueError("No encontré la tabla de movimientos. ¿Es la cartola "
                         "'Consulta Saldos y últimos movimientos'?")
    movimientos = []
    for i in range(inicio + 1, hoja.nrows):
        celda = hoja.cell_value(i, 0)
        if not isinstance(celda, float) or celda < 40000:
            continue
        descripcion = limpiar(hoja.cell_value(i, 3))
        rut = PATRON_RUT.search(descripcion)
        movimientos.append(dict(
            fecha=(EPOCA + timedelta(days=celda)).date(),
            descripcion=descripcion,
            rut=normalizar_rut(rut.group(1)) if rut else None,
            abono=_entero(hoja.cell_value(i, 4)),
            cargo=_entero(hoja.cell_value(i, 5)),
            saldo=_entero(hoja.cell_value(i, 6)),
            codigo=str(hoja.cell_value(i, 1)).split(".")[0].strip() or None))
    return sorted(movimientos, key=lambda m: m["fecha"])


def ya_esta(cur, mov):
    """True si ese movimiento ya está cargado.

    El código de operación identifica una transferencia, pero las compras con
    tarjeta y los cargos del banco vienen sin código: esos se reconocen por
    fecha, montos y descripción juntos. La cartola se vuelve a bajar cada
    semana con los mismos días adentro, así que esto tiene que ser exacto.
    """
    if mov["codigo"] and mov["codigo"] != "0":
        cur.execute("SELECT 1 FROM movimientos_banco WHERE codigo_transferencia = %s",
                    (mov["codigo"],))
        if cur.fetchone():
            return True
    cur.execute("""
        SELECT 1 FROM movimientos_banco
        WHERE fecha = %s AND monto_abono = %s AND monto_cargo = %s
          AND descripcion ILIKE %s
    """, (mov["fecha"], mov["abono"], mov["cargo"], f"{mov['descripcion'][:28]}%"))
    return cur.fetchone() is not None


def insertar(cur, mov):
    cur.execute("""
        INSERT INTO movimientos_banco
            (fecha, rut_emisor, nombre_emisor, descripcion,
             monto_abono, monto_cargo, saldo_diario, conciliado, codigo_transferencia)
        VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE, %s)
    """, (mov["fecha"], mov["rut"], None, f"{mov['descripcion']} [{ORIGEN}]",
          mov["abono"], mov["cargo"], mov["saldo"],
          mov["codigo"] if mov["codigo"] and mov["codigo"] != "0" else None))


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("archivo", help="la cartola .xls bajada del portal")
    p.add_argument("--simular", action="store_true", help="solo mostrar, sin escribir")
    args = p.parse_args()

    movimientos = leer(args.archivo)
    print(f"{Path(args.archivo).name}: {len(movimientos)} movimientos "
          f"({movimientos[0]['fecha']} a {movimientos[-1]['fecha']})\n")

    nuevos, repetidos = [], 0
    with get_conn() as conn, conn.cursor() as cur:
        for mov in movimientos:
            if ya_esta(cur, mov):
                repetidos += 1
            else:
                nuevos.append(mov)
        for mov in nuevos:
            signo = f"+{mov['abono']:,}" if mov["abono"] else f"-{mov['cargo']:,}"
            print(f"  {mov['fecha']}  {signo:>12}  {mov['descripcion'][:44]}")
            if not args.simular:
                insertar(cur, mov)
        if args.simular and nuevos:
            conn.rollback()

    print(f"\n  nuevos: {len(nuevos)}   ya estaban: {repetidos}")
    if args.simular:
        print("  [SIMULACIÓN] no se escribió nada. Quita --simular para aplicar.")
    elif nuevos:
        print(f"  Saldo más reciente de la cartola: ${movimientos[-1]['saldo']:,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
