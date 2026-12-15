"""El saldo del banco se copia de la casilla 'Saldo Total', nunca se deduce.

Reproduce la cartola del 2026-12-14: tres movimientos del mismo día que el
banco lista del más nuevo al más viejo. El script mostraba $848.094 (el saldo
corrido del más viejo) cuando el banco decía $813.094.
"""
from datetime import datetime

import pytest

from scripts import import_cartola as ic

# Serial de Excel del 15-12-2026, como lo exporta el Itaú.
DIA = 46371.0


class HojaFalsa:
    """Imita la hoja de xlrd: filas de 7 columnas, cell_value(i, j)."""

    def __init__(self, filas):
        self.filas = [list(f) + [""] * (7 - len(f)) for f in filas]
        self.nrows = len(self.filas)
        self.ncols = 7

    def cell_value(self, i, j):
        return self.filas[i][j]


def _cartola(saldo_total, saldos_corridos):
    movimientos = [[DIA, "1", "1980", f"Mov {n}", "", 1000, s]
                   for n, s in enumerate(saldos_corridos)]
    return HojaFalsa([
        ["Itaú Empresas"],
        ["", "", "", "", "", "14/12/2026 22:09:12"],
        ["Moneda", "Saldo Total", "Retenciones", "Saldo disponible"],
        ["CLP", saldo_total, 0, saldo_total],
        ["Últimos Movimientos"],
        ["Fecha", "Documentos", "Sucursal", "Movimientos",
         "Depósitos o abonos", "Giros o cargos", "Saldos"],
        *movimientos,
    ])


def test_el_saldo_es_la_casilla_del_banco():
    # Primera fila = la más nueva. El saldo es 813.094, no el 848.094 del fondo.
    hoja = _cartola(813094, [813094, 823094, 848094])
    saldo = ic.leer_saldo(hoja)
    assert saldo["saldo_total"] == 813094
    assert saldo["saldo_disponible"] == 813094
    assert saldo["consultado_en"] == datetime(2026, 12, 14, 22, 9, 12)


def test_si_la_casilla_no_calza_con_el_movimiento_mas_reciente_no_hay_saldo():
    # Un verificador que nunca falla no verifica nada: se altera un valor a propósito.
    hoja = _cartola(813094, [823094, 813094, 848094])
    with pytest.raises(ValueError, match="no calza"):
        ic.leer_saldo(hoja)


def test_sin_casilla_saldo_total_no_inventa_un_saldo():
    hoja = _cartola(813094, [813094])
    hoja.filas[2][1] = "Otra cosa"
    with pytest.raises(ValueError, match="Saldo Total"):
        ic.leer_saldo(hoja)


def test_informar_saldo_no_muestra_numero_si_hay_error(capsys):
    assert ic._informar_saldo(None, "no calza") == 1
    salida = capsys.readouterr().out
    assert "NO CONFIABLE" in salida and "$" not in salida
