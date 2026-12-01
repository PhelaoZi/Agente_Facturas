from datetime import date

import pytest

from app.negocio import caja_semanal as caja


def factura(folio, emision, saldo, nivel=None, semana=None, fecha_cobro=None,
            fecha_historial=None):
    return dict(folio=folio, cliente=f"Cliente {folio}", fecha=emision,
                saldo=saldo, nivel=nivel, semana=semana, fecha_cobro=fecha_cobro,
                fecha_historial=fecha_historial)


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


def test_las_pendientes_no_consultan_conciliaciones(monkeypatch):
    """Por la invariante `conciliaciones ⟹ fecha_pago`, una factura pendiente
    nunca tiene conciliación: restársela era código inalcanzable."""
    cur = CursorFacturas([])
    monkeypatch.setattr(caja.flujo, "obtener_avg_dias_por_cliente", lambda c: {})
    caja._leer_facturas(cur, date(2026, 11, 29))
    assert "conciliaciones" not in cur.sql[0]
    assert "dias_historial" not in cur.sql[0]


# ─── Cobros esperados ─────────────────────────────────────────────────────────
# La tarjeta mostraba $0 de cobros mientras no se marcara factura por factura.
# El 30-nov-2026, con 32 pendientes y ninguna marcada, proyectaba cerrar la
# quincena en $184.618 — con $1,87 millones que el propio historial anunciaba.

def test_el_historial_llena_la_linea_de_cobros_esperados():
    lunes = date(2026, 11, 30)
    facturas = [factura(1, date(2026, 10, 8), 310_002,
                        fecha_historial=date(2026, 12, 2)),
                factura(2, date(2026, 10, 28), 124_000,
                        fecha_historial=date(2026, 12, 9))]
    r = caja.proyectar(lunes, 1_000_000, facturas, [])
    a, b = r["semanas"]
    assert (a["ingresos"], a["esperado"]) == (0, 310_002)
    assert (b["ingresos"], b["esperado"]) == (0, 124_000)
    # El cierre confirmado no se mueve; el esperado arrastra la semana anterior.
    assert (a["saldo_final"], a["cierre_esperado"]) == (1_000_000, 1_310_002)
    assert (b["saldo_final"], b["cierre_esperado"]) == (1_000_000, 1_434_002)


def test_una_factura_ya_decidida_no_se_cuenta_tambien_como_esperada():
    lunes = date(2026, 11, 30)
    facturas = [factura(1, date(2026, 10, 8), 310_002, "alta", lunes,
                        fecha_historial=date(2026, 12, 2)),
                factura(2, date(2026, 10, 8), 124_000, "media", lunes,
                        fecha_historial=date(2026, 12, 3))]
    [a, _] = caja.proyectar(lunes, 0, facturas, [])["semanas"]
    assert (a["ingresos"], a["posibles"], a["esperado"]) == (310_002, 124_000, 0)


def test_la_que_ya_paso_su_fecha_estimada_se_espera_esta_semana():
    lunes = date(2026, 11, 30)
    vieja = factura(1, date(2026, 8, 26), 188_750, fecha_historial=date(2026, 9, 7))
    [a, b] = caja.proyectar(lunes, 0, [vieja], [])["semanas"]
    assert (a["esperado"], b["esperado"]) == (188_750, 0)


def test_sin_historial_no_entra_en_los_esperados():
    lunes = date(2026, 11, 30)
    [a, _] = caja.proyectar(lunes, 0, [factura(1, date(2026, 11, 5), 139_981)], [])["semanas"]
    assert a["esperado"] == 0


# ─── Gastos mensuales ─────────────────────────────────────────────────────────

def _mensual(vencimiento, monto=50_000):
    return dict(descripcion="Contadora", monto=monto, fecha=vencimiento,
                recurrente=True, periodicidad="mensual")


def test_un_gasto_mensual_atrasado_se_cobra_una_sola_vez():
    """Antes entraba dos veces: como atrasado empujado a hoy y como la cuota
    del mes siguiente. Un recurrente es la suscripción, no una deuda que se
    apila cada mes que nadie lo marca pagado."""
    inicio, fin = date(2026, 11, 30), date(2026, 12, 13)
    pagos = caja._pagos_mensuales(_mensual(date(2026, 11, 5)), inicio, fin)
    assert [p["fecha"] for p in pagos] == [date(2026, 12, 5)]


def test_un_gasto_mensual_vencido_sin_cuota_en_la_ventana_se_paga_ahora():
    inicio, fin = date(2026, 11, 30), date(2026, 12, 13)
    pagos = caja._pagos_mensuales(_mensual(date(2026, 11, 28)), inicio, fin)
    assert [p["fecha"] for p in pagos] == [date(2026, 11, 28)]


def test_un_gasto_mensual_que_vence_dentro_de_la_ventana_entra_una_vez():
    inicio, fin = date(2026, 11, 30), date(2026, 12, 13)
    pagos = caja._pagos_mensuales(_mensual(date(2026, 12, 5)), inicio, fin)
    assert [p["fecha"] for p in pagos] == [date(2026, 12, 5)]


# ─── Clave del plan de cobro ──────────────────────────────────────────────────
# La PK de `ventas` es (tipo_documento, folio): el folio solo no identifica un
# documento, y `caja_plan_cobro` lo usaba como clave única.

def test_el_plan_de_cobro_identifica_el_documento_completo():
    plan = caja.validar_plan({"folio": 4805, "nivel": "alta", "semana": "2026-11-30"})
    assert plan["tipo_documento"] == caja.TIPO_FACTURA == 33
