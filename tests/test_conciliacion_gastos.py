"""El cruce de los cargos del banco con las cuentas por pagar.

Lo que estos tests protegen es una sola idea: **calzar por monto no es prueba**.
Un gasto dado por pagado sin haberse pagado desaparece de los pagos previstos
de la caja, y Christian decide con esa cifra si le alcanza la plata.
"""
from datetime import date

import pytest

from app.negocio import conciliacion_gastos as cg


def cargo(id, fecha, monto, descripcion="Transf. A 77755083-7 Bucares"):
    return dict(id=id, fecha=fecha, monto_cargo=monto, descripcion=descripcion)


def gasto(id, vence, monto, descripcion="Gasto", rut=None):
    return dict(id=id, descripcion=descripcion, proveedor=None, monto=monto,
                fecha_vencimiento=vence, rut_proveedor=rut)


# ─── El RUT que trae la glosa ─────────────────────────────────────────────────

@pytest.mark.parametrize("glosa,esperado", [
    ("Transf. A 77755083-7 Bucares", "77755083-7"),
    ("TRANSF. A 13269828-7 RODRIGO", "13269828-7"),
    ("Transf. A 777550837 Bucares", "77755083-7"),      # sin guion
    ("Express Pd Valdivsantiago", None),                 # compra con tarjeta
    ("Transf. De 76714223-4 Le Bis", None),              # es un abono, no un cargo
    ("", None),
])
def test_saca_el_rut_del_destinatario(glosa, esperado):
    assert cg.rut_del_cargo(glosa) == esperado


# ─── Solo el RUT guardado autoriza aplicar solo ───────────────────────────────

def test_con_rut_guardado_y_monto_igual_se_aplica_solo():
    c = [cargo(1, date(2026, 12, 1), 114027)]
    g = [gasto(19, date(2026, 11, 28), 114027, "Bucarest", rut="77755083-7")]
    calces, revisar, _ = cg.analizar(c, g)
    assert len(calces) == 1 and revisar == []
    assert calces[0]["metodo"] == "rut_y_monto"


def test_sin_rut_guardado_el_monto_solo_propone():
    """Es el caso del primer uso: el RUT todavía no está en ningún gasto."""
    c = [cargo(1, date(2026, 12, 1), 114027)]
    g = [gasto(19, date(2026, 11, 28), 114027, "Bucarest")]
    calces, revisar, _ = cg.analizar(c, g)
    assert calces == [] and len(revisar) == 1
    assert revisar[0]["metodo"] == "solo_monto"


def test_el_rut_que_no_corresponde_no_convierte_el_calce_en_seguro():
    """El gasto tiene RUT, pero otro: vuelve a ser una pista por monto."""
    c = [cargo(1, date(2026, 12, 1), 114027)]
    g = [gasto(19, date(2026, 11, 28), 114027, "Bucarest", rut="99999999-9")]
    calces, revisar, _ = cg.analizar(c, g)
    assert calces == [] and len(revisar) == 1


# ─── Los dos falsos positivos del 2026-12-02 ──────────────────────────────────
# La primera versión usaba una ventana de 75 días y daba estos por seguros.

def test_no_calza_un_retiro_propio_con_el_estacionamiento():
    c = [cargo(1, date(2026, 9, 11), 70000, "Transf. A 13433031-7 Christian")]
    g = [gasto(7, date(2026, 6, 30), 70000, "Estacionamiento furgón")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert (calces, revisar) == ([], [])
    assert len(sin_calce) == 1


def test_no_calza_una_transferencia_a_un_tercero_con_las_autopistas():
    c = [cargo(1, date(2026, 8, 18), 100000, "Transf. A 8712970-5 Maria Sole")]
    g = [gasto(16, date(2026, 6, 30), 100000, "TAG y Autopistas estimado")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert (calces, revisar) == ([], [])
    assert len(sin_calce) == 1


# ─── La ventana de fechas ─────────────────────────────────────────────────────

@pytest.mark.parametrize("dias,entra", [
    (0, True), (3, True), (-10, True),
    (-cg.DIAS_ANTES, True), (-cg.DIAS_ANTES - 1, False),
    (cg.DIAS_DESPUES, True), (cg.DIAS_DESPUES + 1, False),
])
def test_la_ventana_se_respeta_en_los_bordes(dias, entra):
    from datetime import timedelta
    vence = date(2026, 11, 28)
    c = [cargo(1, vence + timedelta(days=dias), 50000)]
    g = [gasto(1, vence, 50000, rut="77755083-7")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert bool(calces or revisar) is entra
    assert bool(sin_calce) is not entra


def test_un_monto_distinto_no_calza_aunque_la_fecha_cuadre():
    c = [cargo(1, date(2026, 11, 28), 114000)]
    g = [gasto(1, date(2026, 11, 28), 114027, rut="77755083-7")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert (calces, revisar) == ([], []) and len(sin_calce) == 1


# ─── Varios gastos con el mismo monto ─────────────────────────────────────────

def test_dos_gastos_iguales_proponen_el_mas_cercano_al_vencimiento():
    """Pasa de verdad: el pago semanal a Rodrigo son $125.000 cada semana."""
    c = [cargo(1, date(2026, 12, 3), 125000, "Transf. A 13269828-7 Rodrigo")]
    g = [gasto(36, date(2026, 12, 3), 125000, "Rodrigo", rut="13269828-7"),
         gasto(37, date(2026, 12, 10), 125000, "Rodrigo", rut="13269828-7")]
    calces, revisar, _ = cg.analizar(c, g)
    assert calces == []                       # varias opciones nunca es seguro
    assert revisar[0]["gasto"]["id"] == 36
    assert revisar[0]["opciones"] == [36, 37]


def test_un_gasto_ya_tomado_no_se_ofrece_de_nuevo():
    """Dos cargos iguales no pueden pagar el mismo gasto."""
    c = [cargo(1, date(2026, 12, 3), 125000, "Transf. A 13269828-7 Rodrigo"),
         cargo(2, date(2026, 12, 4), 125000, "Transf. A 13269828-7 Rodrigo")]
    g = [gasto(36, date(2026, 12, 3), 125000, "Rodrigo", rut="13269828-7")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    asignados = [f["gasto"]["id"] for f in calces + revisar]
    assert asignados == [36]
    assert len(sin_calce) == 1


# ─── Varios cargos para el mismo gasto ────────────────────────────────────────

def test_gana_el_cargo_mas_cercano_al_vencimiento_y_no_el_mas_antiguo():
    """El caso de la contadora (2026-12-08).

    El gasto no tenia RUT guardado, asi que los dos cargos de $50.000 calzaban
    por monto. Recorriendo por fecha, el del 30-nov a la cuenta del propio
    Christian se quedaba con el gasto y el verdadero —el del 7-dic a la
    contadora, que la cartola fecha el 9— no alcanzaba a aparecer ni como
    alternativa.
    """
    c = [cargo(2623, date(2026, 11, 30), 50000, "TRANSF. A 13433031-7 CHRISTI"),
         cargo(2639, date(2026, 12, 9), 50000, "TRANSF. A 6022472-2 JOSEFINA")]
    g = [gasto(5, date(2026, 12, 5), 50000, "Contadora")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert calces == []                            # sin RUT guardado, nunca es seguro
    assert [f["cargo"]["id"] for f in revisar] == [2639]
    assert revisar[0]["rut"] == "6022472-2"        # el RUT que se aprende es el de ella
    assert [x["id"] for x in sin_calce] == [2623]


def test_el_cargo_con_el_rut_guardado_le_gana_al_que_solo_calza_por_monto():
    """La fuerza manda sobre la cercania: un RUT que coincide no se pierde
    porque otro cargo cayera mas cerca del vencimiento."""
    c = [cargo(1, date(2026, 12, 5), 50000, "TRANSF. A 13433031-7 CHRISTI"),
         cargo(2, date(2026, 12, 9), 50000, "TRANSF. A 6022472-2 JOSEFINA")]
    g = [gasto(5, date(2026, 12, 5), 50000, "Contadora", rut="6022472-2")]
    calces, revisar, sin_calce = cg.analizar(c, g)
    assert [f["cargo"]["id"] for f in calces] == [2]
    assert revisar == [] and [x["id"] for x in sin_calce] == [1]


# ─── Lo que se escribe ────────────────────────────────────────────────────────

class CursorFalso:
    def __init__(self):
        self.escrituras = []

    def execute(self, sql, params=None):
        self.escrituras.append((" ".join(sql.split()), params))


def test_aplicar_marca_pagado_guarda_el_cargo_y_aprende_el_rut():
    fila = dict(cargo=cargo(1, date(2026, 12, 1), 114027),
                gasto=gasto(19, date(2026, 11, 28), 114027),
                metodo="solo_monto", rut="77755083-7", opciones=[19])
    cur = CursorFalso()
    assert cg.aplicar(cur, [fila]) == 1
    gasto_sql, gasto_params = cur.escrituras[0]
    assert "pagado = TRUE" in gasto_sql and "movimiento_banco_id" in gasto_sql
    # COALESCE: un RUT ya guardado no se pisa con el de este cargo.
    assert "COALESCE(rut_proveedor" in gasto_sql
    assert gasto_params == (date(2026, 12, 1), 1, "77755083-7", 19)
    assert "pagado IS NOT TRUE" in gasto_sql     # no re-marca uno ya pagado
    mov_sql, mov_params = cur.escrituras[1]
    assert "movimientos_banco SET conciliado = TRUE" in mov_sql
    assert mov_params == (1,)


def test_sin_rut_en_la_glosa_no_se_inventa_uno():
    fila = dict(cargo=cargo(1, date(2026, 12, 1), 2790, "Santo Gelato"),
                gasto=gasto(5, date(2026, 11, 28), 2790),
                metodo="solo_monto", rut=None, opciones=[5])
    cur = CursorFalso()
    cg.aplicar(cur, [fila])
    assert cur.escrituras[0][1][2] is None
