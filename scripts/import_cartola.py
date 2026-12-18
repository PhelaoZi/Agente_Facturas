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

EL SALDO SE COPIA, NO SE DEDUCE
------------------------------
El saldo sale de la casilla "Saldo Total" que imprime el banco arriba de la
cartola, y se guarda en `saldo_banco` con la hora de la consulta. Antes se
tomaba del "último" movimiento, pero dentro de un día el banco lista del más
nuevo al más viejo y el script terminaba mostrando el saldo del más viejo
(2026-12-10 y 2026-12-14, dos veces un número que no era el del banco).

Como red, el saldo de la casilla tiene que ser igual al saldo corrido del
movimiento más reciente (la primera fila de la tabla). Si no calza, no se
guarda ni se muestra ningún saldo y el script termina con error.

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


def abrir(ruta):
    return xlrd.open_workbook(ruta).sheet_by_index(0)


def _fila_movimientos(hoja):
    """Índice de la fila de encabezados de la tabla de movimientos."""
    inicio = next((i for i in range(hoja.nrows)
                   if limpiar(hoja.cell_value(i, 0)).lower() == "fecha"
                   and "movimiento" in limpiar(hoja.cell_value(i, 3)).lower()), None)
    if inicio is None:
        raise ValueError("No encontré la tabla de movimientos. ¿Es la cartola "
                         "'Consulta Saldos y últimos movimientos'?")
    return inicio


def _es_movimiento(hoja, i):
    celda = hoja.cell_value(i, 0)
    return isinstance(celda, float) and celda >= 40000


def leer_saldo(hoja):
    """Saldo que informa el banco en la cabecera, verificado contra la tabla.

    Devuelve dict(consultado_en, saldo_total, saldo_disponible). Lanza
    ValueError si no encuentra la casilla, o si no calza con el saldo corrido
    del movimiento más reciente: en ese caso no hay saldo confiable que dar.
    """
    cab = next((i for i in range(hoja.nrows)
                if limpiar(hoja.cell_value(i, 0)).lower() == "moneda"
                and limpiar(hoja.cell_value(i, 1)).lower() == "saldo total"), None)
    if cab is None or cab + 1 >= hoja.nrows:
        raise ValueError("No encontré la casilla 'Saldo Total' en la cartola.")
    saldo_total = _entero(hoja.cell_value(cab + 1, 1))
    saldo_disponible = _entero(hoja.cell_value(cab + 1, 3))

    # El banco lista los movimientos del más nuevo al más viejo: la primera
    # fila de la tabla es la más reciente y su saldo corrido debe ser el total.
    inicio = _fila_movimientos(hoja)
    primera = next((i for i in range(inicio + 1, hoja.nrows) if _es_movimiento(hoja, i)), None)
    if primera is not None:
        corrido = _entero(hoja.cell_value(primera, 6))
        if corrido != saldo_total:
            raise ValueError(f"El 'Saldo Total' del banco (${saldo_total:,}) no calza con el "
                             f"saldo del movimiento más reciente (${corrido:,}).")

    return dict(consultado_en=_hora_consulta(hoja), saldo_total=saldo_total,
                saldo_disponible=saldo_disponible)


def _hora_consulta(hoja):
    """Fecha y hora que el banco imprime en la cartola ('14/12/2026 22:09:12')."""
    for i in range(min(hoja.nrows, 8)):
        for j in range(hoja.ncols):
            texto = limpiar(hoja.cell_value(i, j))
            try:
                return datetime.strptime(texto, "%d/%m/%Y %H:%M:%S")
            except ValueError:
                continue
    raise ValueError("No encontré la fecha y hora de la consulta en la cartola.")


def guardar_saldo(cur, saldo, archivo):
    """Una fila por cartola: bajar la misma consulta dos veces no la duplica."""
    cur.execute("""
        INSERT INTO saldo_banco (consultado_en, saldo_total, saldo_disponible, archivo)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (consultado_en) DO NOTHING
    """, (saldo["consultado_en"], saldo["saldo_total"], saldo["saldo_disponible"], archivo))


def leer(hoja):
    """Movimientos de la cartola, de la más antigua a la más nueva."""
    inicio = _fila_movimientos(hoja)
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

    nombre = Path(args.archivo).name
    hoja = abrir(args.archivo)
    movimientos = leer(hoja)
    print(f"{nombre}: {len(movimientos)} movimientos "
          f"({movimientos[0]['fecha']} a {movimientos[-1]['fecha']})\n")

    # El saldo se lee antes de escribir nada; si no es confiable, se avisa al final.
    try:
        saldo, error_saldo = leer_saldo(hoja), None
    except ValueError as e:
        saldo, error_saldo = None, str(e)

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
        if saldo and not args.simular:
            guardar_saldo(cur, saldo, nombre)
        if args.simular:
            conn.rollback()

    print(f"\n  nuevos: {len(nuevos)}   ya estaban: {repetidos}")
    if args.simular:
        print("  [SIMULACIÓN] no se escribió nada. Quita --simular para aplicar.")
    return _informar_saldo(saldo, error_saldo)


def _informar_saldo(saldo, error):
    """Imprime el saldo del banco, o el motivo por el que no hay uno confiable."""
    if error:
        print(f"\n  ⚠ SALDO NO CONFIABLE: {error}")
        print("    No se guardó ni se muestra ningún saldo. Revisar la cartola a mano.")
        return 1
    monto = f"{saldo['saldo_total']:,}".replace(",", ".")  # formato chileno: $813.094
    print(f"\n  Saldo según el banco (casilla 'Saldo Total', consulta del "
          f"{saldo['consultado_en']:%d-%m-%Y %H:%M}): ${monto}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
