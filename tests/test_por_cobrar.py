# -*- coding: utf-8 -*-
"""El comando que contesta "¿qué me queda por cobrar?".

Nace de dos errores del 2026-12-09, los dos en la misma respuesta: la lista
salió de un criterio inventado (el ritmo de cada cliente en vez del plazo
comercial) y el total lo sumé a mano, $70.000 arriba. Cuando se trabaja con la
contabilidad de alguien, una cifra que no se puede verificar no sirve.

Estos tests fijan las dos cosas: que el total sea la suma de lo que se imprime,
y que el ritmo del cliente no cambie la lista.
"""
import re
from datetime import date

import pytest

from app.negocio import cobranza_semanal as cs
from scripts import por_cobrar

HOY = date(2026, 12, 1)


class CursorFalso:
    def __init__(self, filas):
        self.filas = filas

    def execute(self, sql, params=None):
        pass

    def fetchall(self):
        return self.filas


def factura(folio, fecha, monto, rut="1-9", cliente="CLIENTE", estado="activo"):
    return dict(folio=folio, fecha=fecha, rut_cliente=rut, razon_social=cliente,
                total=monto, estado=estado)


@pytest.fixture
def informe_todas(monkeypatch):
    """El texto de `--todas`: la deuda viva completa, vencida o no."""
    def _informe(filas, ritmos=None):
        monkeypatch.setattr(cs.flujo, "obtener_avg_dias_por_cliente",
                            lambda cur: ritmos or {})
        datos = cs.armar(CursorFalso(filas), hoy=HOY)
        return "\n".join(por_cobrar.render_todas(datos))
    return _informe


@pytest.fixture
def informe(monkeypatch):
    """Devuelve el texto que imprimiría el comando con esas facturas."""
    def _informe(filas, ritmos=None):
        monkeypatch.setattr(cs.flujo, "obtener_avg_dias_por_cliente",
                            lambda cur: ritmos or {})
        datos = cs.armar(CursorFalso(filas), hoy=HOY)
        return "\n".join(por_cobrar.render(datos))
    return _informe


def _montos_de_las_facturas(texto):
    """Los montos de cada línea de factura, como enteros."""
    return [int(m.replace(".", ""))
            for linea in texto.splitlines() if "emitida" in linea
            for m in re.findall(r"\$([\d.]+)", linea)]


def _total_declarado(texto):
    linea = next(l for l in texto.splitlines() if "TOTAL POR COBRAR" in l)
    return int(re.findall(r"\$([\d.]+)", linea)[0].replace(".", ""))


# ─── La cifra no la suma nadie que pueda equivocarse ──────────────────────────

def test_el_total_es_la_suma_de_las_lineas_impresas(informe):
    texto = informe([
        factura(4730, date(2026, 7, 8), 188_750, "77352780-6", "EBANO"),
        factura(4825, date(2026, 10, 1), 139_981, "77220069-2", "VDT"),
        factura(4827, date(2026, 10, 1), 186_002, "76364354-9", "A Y C"),
        factura(4828, date(2026, 10, 1), 248_002, "76701686-7", "INVERSIONES"),
        factura(4830, date(2026, 10, 2), 139_981, "76358171-3", "LES DIX VINS"),
    ])
    montos = _montos_de_las_facturas(texto)
    assert len(montos) == 5
    assert _total_declarado(texto) == sum(montos) == 902_716


def test_el_total_sigue_cuadrando_cuando_un_cliente_trae_varias(informe):
    """El monto del cliente es un subtotal: no puede contarse dos veces."""
    texto = informe([
        factura(1, date(2026, 10, 1), 100_000, "1-9", "UNO"),
        factura(2, date(2026, 10, 2), 50_000, "1-9", "UNO"),
        factura(3, date(2026, 10, 3), 25_000, "2-7", "DOS"),
    ])
    assert _total_declarado(texto) == sum(_montos_de_las_facturas(texto)) == 175_000


# ─── El criterio es el plazo, nunca el ritmo ─────────────────────────────────

def test_el_ritmo_del_cliente_no_cambia_la_lista(informe):
    """Fue el error de fondo: A&C paga a 40 días, así que por su ritmo "todavía
    no tocaba" y quedó fuera, aunque llevaba 35 días y era reclamable."""
    filas = [factura(1, date(2026, 10, 20), 100_000, "1-9", "LENTO"),
             factura(2, date(2026, 11, 20), 50_000, "2-7", "RAPIDO")]
    sin_ritmo = informe(filas)
    con_ritmo = informe(filas, ritmos={"1-9": 90, "2-7": 3})
    assert _montos_de_las_facturas(sin_ritmo) == _montos_de_las_facturas(con_ritmo)
    assert _total_declarado(con_ritmo) == 100_000      # la de 11 días no entra


def test_una_factura_dentro_del_plazo_no_entra(informe):
    texto = informe([factura(1, date(2026, 11, 20), 50_000)])   # 11 días
    assert "No hay facturas vencidas" in texto
    assert _total_declarado(texto) == 0
    assert "1 factura(s) todavía dentro del plazo" in texto


def test_un_cliente_incobrable_no_suma(informe):
    texto = informe([
        factura(1, date(2026, 10, 1), 100_000, "1-9", "ACTIVO"),
        factura(2, date(2026, 10, 1), 900_000, "2-7", "QUEBRADO", estado="incobrable"),
    ])
    assert _total_declarado(texto) == 100_000
    assert "900.000" in texto        # se informa aparte, no desaparece
    assert "incobrables" in texto


def test_el_encabezado_dice_el_plazo_con_que_se_armo(informe):
    """Para que quien lea la salida sepa con qué regla se hizo, sin preguntar."""
    assert "plazo comercial 30 días" in informe([])


# ─── La lista completa ───────────────────────────────────────────────────────

def _cifra(linea):
    """El primer monto de una linea, como entero. Sin regex: menos que romper."""
    trozo = linea.split("$", 1)[1]
    return int("".join(c for c in trozo if c.isdigit() or c == ".").replace(".", ""))


def test_todas_incluye_las_en_plazo_y_su_total_tambien_cuadra(informe_todas):
    texto = informe_todas([
        factura(1, date(2026, 10, 20), 100_000, "1-9", "VENCIDA"),
        factura(2, date(2026, 11, 20), 50_000, "2-7", "EN PLAZO"),
    ])
    montos = _montos_de_las_facturas(texto)
    assert sorted(montos) == [50_000, 100_000]
    total = _cifra(next(l for l in texto.splitlines() if "TOTAL PENDIENTE" in l))
    assert total == sum(montos) == 150_000


def test_todas_distingue_lo_vencido_de_lo_que_no(informe_todas):
    """Sin la distincion la lista sirve para mirar pero no para salir a cobrar,
    que es justo la confusion que hay que evitar."""
    texto = informe_todas([
        factura(1, date(2026, 10, 20), 100_000, "1-9", "VENCIDA"),
        factura(2, date(2026, 11, 20), 50_000, "2-7", "EN PLAZO"),
    ])
    assert "dias vencida" in texto and "vence 2026-12-20" in texto
    assert _cifra(next(l for l in texto.splitlines() if "ya vencido" in l)) == 100_000
