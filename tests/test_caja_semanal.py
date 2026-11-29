from datetime import date

import pytest

from app.negocio import caja_semanal as caja


def factura(folio, emision, saldo, nivel=None, semana=None, fecha_cobro=None):
    return dict(folio=folio, cliente=f"Cliente {folio}", fecha=emision,
                saldo=saldo, nivel=nivel, semana=semana, fecha_cobro=fecha_cobro)


def test_domingo_abre_lunes_y_la_proxima_semana_arrastra_saldo():
    lunes = date(2026, 11, 30)
    siguiente = date(2026, 12, 7)
    facturas = [
        factura(1, date(2026, 10, 1), 310_002, "alta", lunes),
        factura(2, date(2026, 11, 4), 188_750, "media", lunes),
        factura(3, date(2026, 10, 28), 124_000, "alta", siguiente),
    ]
    pagos = [dict(fecha=date(2026, 11, 28), monto=100_000, descripcion="Bucarest")]
    r = caja.proyectar(date(2026, 11, 29), 1_371_265, facturas, pagos)
    a,b = r["semanas"]
    assert (a["inicio"], a["fin"], b["inicio"]) == (lunes, date(2026, 12, 6), siguiente)
    assert (a["egresos"], a["ingresos"], a["posibles"], a["saldo_final"]) == (
        100_000, 310_002, 188_750, 1_581_267)
    assert (b["saldo_inicial"], b["ingresos"], b["saldo_final"]) == (1_581_267, 124_000, 1_705_267)
    assert [f["estado"] for f in a["facturas"]] == ["vencida", "vence", "vencida"]
    assert a["dias"][-1]["ingresos"] == 310_002


def test_plan_caducado_sigue_visible_y_un_saldo_faltante_no_se_inventa():
    ficha = factura(1, date(2026, 10, 1), 150, "alta", date(2026, 11, 23))
    r = caja.proyectar(date(2026, 11, 30), None, [ficha], [])
    primera = r["semanas"][0]
    assert primera["facturas"][0]["estado"] == "vencida"
    assert primera["facturas"][0]["nivel"] == "revisar"
    assert primera["ingresos"] == 0
    assert primera["saldo_final"] is None


def test_plan_rechaza_fecha_ajena_a_la_semana():
    with pytest.raises(ValueError, match="semana"):
        caja.validar_plan({"folio": 4805, "nivel": "alta", "semana": "2026-11-30",
                          "fecha_cobro": "2026-12-07"})


# ─── Historial de pago: misma fuente que el flujo de caja ─────────────────────
# Hasta el 2026-11-29 el historial salía de `conciliaciones`, que es incompleta
# por diseño (los pagos importados del Excel no generan fila ahí). Resultado:
# Brothers, Toro, Amadeus y Fylgja, con 10 pagos registrados cada uno, salían
# como "Historial insuficiente", y a otros les faltaban 6 a 8 días.

class CursorFacturas:
    """Devuelve una factura pendiente; registra el SQL ejecutado."""
    def __init__(self, filas):
        self.filas, self.sql = filas, []

    def execute(self, sql, params=None):
        self.sql.append(sql)

    def fetchall(self):
        return self.filas


def test_el_historial_sale_de_los_dias_de_pago_oficiales(monkeypatch):
    emision = date(2026, 11, 2)
    cur = CursorFacturas([dict(folio=4819, rut_cliente="1-9", cliente="Brothers",
                               fecha=emision, saldo=188_750, nivel=None,
                               semana=None, fecha_cobro=None)])
    monkeypatch.setattr(caja.flujo, "obtener_avg_dias_por_cliente",
                        lambda c: {"1-9": 42.6})

    [f] = caja._leer_facturas(cur, date(2026, 11, 29))

    assert f["dias_historial"] == 43
    assert f["fecha_historial"] == date(2026, 12, 15)


def test_sin_historial_suficiente_no_se_inventa_una_fecha(monkeypatch):
    cur = CursorFacturas([dict(folio=1, rut_cliente="2-7", cliente="Nuevo",
                               fecha=date(2026, 11, 2), saldo=100, nivel=None,
                               semana=None, fecha_cobro=None)])
    monkeypatch.setattr(caja.flujo, "obtener_avg_dias_por_cliente", lambda c: {})

    [f] = caja._leer_facturas(cur, date(2026, 11, 29))

    assert f["dias_historial"] is None and f["fecha_historial"] is None


def test_conciliaciones_ya_no_decide_cuanto_demora_un_cliente(monkeypatch):
    """Sigue sirviendo para restar abonos parciales, no para el historial."""
    cur = CursorFacturas([])
    monkeypatch.setattr(caja.flujo, "obtener_avg_dias_por_cliente", lambda c: {})
    caja._leer_facturas(cur, date(2026, 11, 29))
    assert "dias_historial" not in cur.sql[0]
