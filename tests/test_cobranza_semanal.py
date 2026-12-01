"""La cobranza de la semana: qué se cobra, qué se mira y qué debería entrar.

Lo que estos tests protegen es la distinción que pidió Christian: el plazo
comercial de 30 días manda en la lista del lunes —es lo acordado y lo que se
puede reclamar— y el ritmo de cada cliente manda en la cartera, que es lo que
anticipa el problema. Mezclarlos devuelve a la lista gente que todavía no se
atrasa, y cada nombre de más es un WhatsApp de más para el socio.
"""
from datetime import date

import pytest

from app.negocio import cobranza_semanal as cs

HOY = date(2026, 12, 1)       # martes; el lunes de su semana es el 30-11
LUNES = date(2026, 11, 30)


class CursorFalso:
    """Devuelve las filas que se le dan, con la forma del SELECT real."""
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
def armar(monkeypatch):
    """Arma los datos con el ritmo de pago que cada test decida."""
    def _armar(filas, ritmos=None, carpeta=""):
        monkeypatch.setattr(cs.flujo, "obtener_avg_dias_por_cliente",
                            lambda cur: ritmos or {})
        return cs.armar(CursorFalso(filas), hoy=HOY, carpeta_pdf=carpeta)
    return _armar


# ─── La lista del lunes: el plazo, no el ritmo ────────────────────────────────

def test_solo_entran_las_que_pasaron_el_plazo(armar):
    d = armar([factura(1, date(2026, 10, 20), 100_000),     # 42 días: vencida
               factura(2, date(2026, 11, 20), 50_000)])     # 11 días: en plazo
    assert [f["folio"] for c in d["cobro"] for f in c["facturas"]] == [1]
    assert d["cobro_total"] == 100_000
    assert d["cartera_facturas"] == 2      # la cartera sí las muestra las dos


def test_la_que_cumple_justo_30_dias_todavia_no_se_cobra(armar):
    """Vence el día 30; recién al 31 se sale a cobrar."""
    d = armar([factura(1, HOY.replace(day=1), 10_000)])      # 30 días exactos
    assert d["cobro"] == []


def test_un_cliente_que_paga_lento_igual_entra_al_cobro(armar):
    """El plazo es lo acordado: que suela demorar no le da más días."""
    d = armar([factura(1, date(2026, 10, 20), 100_000)], ritmos={"1-9": 45.0})
    assert len(d["cobro"]) == 1
    assert d["cobro"][0]["ritmo"] == 45


def test_las_facturas_se_agrupan_por_cliente(armar):
    """El socio manda un mensaje por cliente, no uno por factura."""
    d = armar([factura(1, date(2026, 10, 1), 10_000, "1-9", "UNO"),
               factura(2, date(2026, 10, 2), 20_000, "1-9", "UNO"),
               factura(3, date(2026, 10, 3), 30_000, "2-7", "DOS")])
    assert len(d["cobro"]) == 2
    uno = next(c for c in d["cobro"] if c["rut"] == "1-9")
    assert len(uno["facturas"]) == 2 and uno["total"] == 30_000


def test_el_cobro_ordena_por_lo_mas_atrasado(armar):
    d = armar([factura(1, date(2026, 10, 20), 10_000, "1-9"),
               factura(2, date(2026, 8, 1), 20_000, "2-7")])
    assert [c["rut"] for c in d["cobro"]] == ["2-7", "1-9"]
    assert d["cobro"][0]["atraso_max"] == (HOY - date(2026, 8, 31)).days


def test_los_incobrables_quedan_fuera_del_cobro_y_de_la_cartera(armar):
    d = armar([factura(1, date(2026, 1, 1), 99_000, "9-9", "QUEBRADO",
                       estado="incobrable")])
    assert d["cobro"] == [] and d["cartera"] == []
    assert d["incobrable_total"] == 99_000 and d["incobrable_facturas"] == 1


# ─── La cartera: el ritmo, no el plazo ────────────────────────────────────────

def test_la_cartera_mide_el_exceso_contra_el_ritmo_del_cliente(armar):
    """Uno paga a 12 días y lleva 31; el otro paga a 45 y lleva los mismos 31."""
    d = armar([factura(1, date(2026, 10, 31), 10_000, "1-9", "RAPIDO"),
               factura(2, date(2026, 10, 31), 10_000, "2-7", "LENTO")],
              ritmos={"1-9": 12.0, "2-7": 45.0})
    rapido = next(c for c in d["cartera"] if c["rut"] == "1-9")
    lento = next(c for c in d["cartera"] if c["rut"] == "2-7")
    assert rapido["exceso"] == 31 - 12
    assert lento["exceso"] == 31 - 45          # negativo: aún no se atrasa
    assert d["cartera"][0]["rut"] == "1-9"     # primero el que más se pasó


def test_sin_historial_la_cartera_no_inventa_un_exceso(armar):
    d = armar([factura(1, date(2026, 11, 20), 10_000)])
    assert d["cartera"][0]["ritmo"] is None
    assert d["cartera"][0]["exceso"] is None


def test_la_cartera_marca_lo_que_esta_en_cobro(armar):
    d = armar([factura(1, date(2026, 10, 1), 10_000, "1-9"),
               factura(2, date(2026, 11, 25), 10_000, "2-7")])
    assert next(c for c in d["cartera"] if c["rut"] == "1-9")["en_cobro"] is True
    assert next(c for c in d["cartera"] if c["rut"] == "2-7")["en_cobro"] is False


# ─── La proyección ────────────────────────────────────────────────────────────

def test_cada_factura_cae_en_la_semana_en_que_ese_cliente_suele_pagar(armar):
    """Emitida el 10-11 y paga a 30 días -> 10-12, que es la semana del 07-12."""
    d = armar([factura(1, date(2026, 11, 10), 100_000)], ritmos={"1-9": 30.0})
    assert d["semanas"][1]["monto"] == 100_000
    assert d["semanas"][1]["inicio"] == "2026-12-07"
    assert [s["monto"] for s in d["semanas"]] == [0, 100_000, 0, 0]


def test_lo_que_ya_paso_su_fecha_se_arrastra_a_la_semana_en_curso(armar):
    """No desaparece del cuadro por estar atrasado: se muestra y se marca."""
    d = armar([factura(1, date(2026, 8, 1), 80_000)], ritmos={"1-9": 10.0})
    assert d["semanas"][0]["monto"] == 80_000
    assert d["semanas"][0]["atrasado"] == 80_000
    assert d["semanas"][0]["inicio"] == LUNES.isoformat()


def test_sin_historial_se_proyecta_con_el_plazo_acordado(armar):
    """Es lo único pactado con ese cliente; inventar un promedio sería peor."""
    d = armar([factura(1, date(2026, 11, 12), 60_000)])     # +30 -> 12-12
    assert d["semanas"][1]["monto"] == 60_000


def test_lo_que_cae_despues_de_cuatro_semanas_se_reporta_aparte(armar):
    d = armar([factura(1, date(2026, 11, 28), 70_000)], ritmos={"1-9": 60.0})
    assert sum(s["monto"] for s in d["semanas"]) == 0
    assert d["mas_alla"] == {"monto": 70_000, "n": 1}


def test_la_proyeccion_cubre_toda_la_cartera_sin_perder_ni_duplicar(armar):
    filas = [factura(i, date(2026, 10, 1 + i), 10_000 * i, f"{i}-9") for i in range(1, 6)]
    d = armar(filas, ritmos={"1-9": 5.0, "2-9": 35.0, "3-9": 70.0})
    repartido = sum(s["monto"] for s in d["semanas"]) + d["mas_alla"]["monto"]
    assert repartido == d["cartera_total"] == sum(f["total"] for f in filas)


# ─── La carpeta de los PDF ────────────────────────────────────────────────────

def test_la_pagina_sabe_donde_quedaron_los_pdf(armar):
    d = armar([factura(1, date(2026, 10, 1), 10_000)], carpeta="C:/Cobranza")
    assert d["carpeta_pdf"] == "C:/Cobranza"


def test_sin_carpeta_la_pagina_no_promete_pdf_que_no_existen(armar):
    assert armar([factura(1, date(2026, 10, 1), 10_000)])["carpeta_pdf"] == ""
