# -*- coding: utf-8 -*-
"""El conciliador no debe dejar como deuda una factura que sí se pagó.

Los dos casos de abajo son reales (revisión del 2026-11-30, cruzando las
cartolas completas del Itaú contra la base):

* **Calce cruzado.** A&C (76364354-9) e Inversiones (76701686-7) son el mismo
  grupo y se pagan facturas cruzadas. El abono de $310.002 del 12-nov salió de
  Inversiones y el folio 4805 de A&C era candidato. Los folios 4823 y 4833
  también calzan agrupados, así que la operación real queda en revisión.
* **Desempate.** Ébano (77352780-6) paga entre 6 y 9 días. El único abono de
  $188.750 del año calzaba con dos facturas idénticas y FIFO le dio la de 54
  días (folio 4730) en vez de la de 5 (folio 4776).
"""
from datetime import date

import pytest

from scripts.conciliar_banco import (analizar, aplicar_conciliacion, buscar_calce,
                                     desempatar, normalizar_rut)

A_Y_C = "76364354-9"
INVERSIONES = "76701686-7"
EBANO = "77352780-6"
MARINA = "77126823-4"  # sin grupo declarado


class FakeCursor:
    """Cursor falso: solo guarda los SQL y los parámetros que recibe."""

    def __init__(self):
        self.sqls = []
        self.params_list = []

    def execute(self, sql, params=None):
        self.sqls.append(sql)
        self.params_list.append(params)


def _factura(folio, fecha, monto, rut, razon="CLIENTE"):
    return {"folio": folio, "fecha": fecha, "rut_cliente": rut,
            "razon_social_receptor": razon, "monto_total_ajustado": monto,
            "monto_total": monto}


def _abono(mov_id, fecha, monto, rut, nombre="EMISOR"):
    return {"id": mov_id, "fecha": fecha, "rut_emisor": rut,
            "nombre_emisor": nombre, "monto_abono": monto,
            "codigo_transferencia": None}


@pytest.mark.parametrize("incluir_4805", [True, False])
def test_operacion_en_revision_no_se_propone_ni_se_aplica(incluir_4805, capsys):
    from scripts.conciliar_banco import mostrar_reporte

    movimiento = {**_abono(1057, date(2026, 11, 12), 310002, INVERSIONES),
                  "codigo_transferencia": "616892271"}
    facturas = {
        INVERSIONES: [_factura(4823, date(2026, 10, 28), 124000, INVERSIONES),
                      _factura(4833, date(2026, 11, 11), 186002, INVERSIONES)],
        A_Y_C: [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)] if incluir_4805 else [],
    }
    exactos, sin_match, sin_cliente = analizar([movimiento], facturas)
    assert exactos == []
    mostrar_reporte(exactos, sin_match, sin_cliente)
    reporte = capsys.readouterr().out
    assert "616892271" in reporte and "4805" in reporte

    cur = FakeCursor()
    propuesta_anterior = buscar_calce(movimiento, facturas, {})
    with pytest.raises(ValueError, match="616892271"):
        aplicar_conciliacion(cur, [(movimiento, propuesta_anterior)])
    assert cur.sqls == []


# ---------------------------------------------------------------- RUT canónico

@pytest.mark.parametrize("entrada, esperado", [
    ("77220069-2", "77220069-2"),   # ya canónico
    ("772200692",  "77220069-2"),   # como lo guardó el banco, sin guión
    ("77.220.069-2", "77220069-2"),  # con puntos
    ("12025989K",  "12025989-K"),   # verificador K pegado
    ("12025989k",  "12025989-K"),   # minúscula
])
def test_normalizar_rut_deja_el_formato_con_guion(entrada, esperado):
    """Las tres formas que conviven en movimientos_banco colapsan en una.

    Sin esto, un abono guardado como '772200692' no calzaba con el cliente
    '77220069-2' y el conciliador lo descartaba sin mirar los montos: eran 318
    abonos por $47,7 millones.
    """
    assert normalizar_rut(entrada) == esperado


def test_normalizar_rut_tolera_vacios():
    assert normalizar_rut(None) is None
    assert normalizar_rut("") is None


# ------------------------------------------------------- Grupos de empresas

def test_abono_de_la_hermana_calza_con_la_factura_exacta():
    """Prueba la prioridad de la heurística sin el bloqueo de la operación real.

    Inversiones tenía dos facturas propias que sumadas daban exactamente lo
    mismo ($124.000 + $186.002). La heurística prioriza el candidato individual.
    """
    facturas = {
        INVERSIONES: [_factura(4823, date(2026, 10, 28), 124000, INVERSIONES),
                      _factura(4833, date(2026, 11, 11), 186002, INVERSIONES)],
        A_Y_C:       [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)],
    }
    mov = _abono(1057, date(2026, 11, 12), 310002, INVERSIONES)

    calce = buscar_calce(mov, facturas, {})

    assert [f["folio"] for f in calce["facturas"]] == [4805]
    assert calce["cruzado"] is True
    assert calce["rut_facturado"] == A_Y_C
    assert calce["rut_pagador"] == INVERSIONES
    assert calce["grupo"] == "Santa Cebada"


def test_la_factura_propia_le_gana_a_la_de_la_hermana():
    """Con calce exacto en las dos, el RUT que transfirió va primero."""
    facturas = {
        INVERSIONES: [_factura(4804, date(2026, 10, 8), 310002, INVERSIONES)],
        A_Y_C:       [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)],
    }
    mov = _abono(1060, date(2026, 11, 6), 310002, INVERSIONES)

    calce = buscar_calce(mov, facturas, {})

    assert [f["folio"] for f in calce["facturas"]] == [4804]
    assert calce["cruzado"] is False
    assert calce["grupo"] is None


def test_sin_grupo_declarado_no_se_cruza_nada():
    """El grupo se declara a mano: un RUT ajeno no paga facturas de otro.

    Es la mitad que protege: un falso positivo acá marca como pagada una
    factura que nadie pagó.
    """
    facturas = {A_Y_C: [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)]}
    mov = _abono(99, date(2026, 11, 12), 310002, MARINA)

    assert buscar_calce(mov, facturas, {}) is None


def test_el_abono_cruzado_queda_marcado_en_conciliaciones():
    """La fila debe decir quién pagó y por qué camino se decidió."""
    calce = {
        "facturas":      [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)],
        "rut_facturado": A_Y_C,
        "rut_pagador":   INVERSIONES,
        "cruzado":       True,
        "grupo":         "Santa Cebada",
        "desempate":     "patron_pago",
        "candidatos":    2,
    }
    cur = FakeCursor()

    aplicar_conciliacion(cur, [(_abono(1057, date(2026, 11, 12), 310002, INVERSIONES),
                                calce)])

    insert = next(p for sql, p in zip(cur.sqls, cur.params_list)
                  if "INSERT INTO conciliaciones" in sql)
    assert insert[-3:] == (INVERSIONES, "grupo_empresas", "patron_pago")


def test_el_calce_directo_se_marca_como_rut_propio():
    calce = {
        "facturas":      [_factura(4804, date(2026, 10, 8), 310002, INVERSIONES)],
        "rut_facturado": INVERSIONES,
        "rut_pagador":   INVERSIONES,
        "cruzado":       False,
        "grupo":         None,
        "desempate":     None,
        "candidatos":    1,
    }
    cur = FakeCursor()

    aplicar_conciliacion(cur, [(_abono(1060, date(2026, 11, 6), 310002, INVERSIONES),
                                calce)])

    insert = next(p for sql, p in zip(cur.sqls, cur.params_list)
                  if "INSERT INTO conciliaciones" in sql)
    assert insert[-3:] == (INVERSIONES, "rut_propio", None)


# ------------------------------------------------- Desempate por patrón de pago

def _caso_ebano():
    """Las dos facturas de $188.750 y el abono del 31-ago que las calza."""
    facturas = {EBANO: [_factura(4730, date(2026, 7, 8), 188750, EBANO, "EBANO"),
                        _factura(4776, date(2026, 8, 26), 188750, EBANO, "EBANO")]}
    mov = _abono(594715932, date(2026, 8, 31), 188750, EBANO, "EBANO SPA")
    return facturas, mov


def test_el_patron_de_pago_le_gana_a_fifo():
    """Ébano paga a ~7 días: el abono es de la factura de 5 días, no de la de 54."""
    facturas, mov = _caso_ebano()

    calce = buscar_calce(mov, facturas, {EBANO: 7.0})

    assert [f["folio"] for f in calce["facturas"]] == [4776]
    assert calce["desempate"] == "patron_pago"
    assert calce["candidatos"] == 2


def test_sin_patron_conocido_sigue_ganando_la_mas_antigua():
    """Sin promedio no hay con qué decidir; FIFO queda como criterio de base."""
    facturas, mov = _caso_ebano()

    calce = buscar_calce(mov, facturas, {})

    assert [f["folio"] for f in calce["facturas"]] == [4730]
    assert calce["desempate"] == "fifo"


def test_un_solo_candidato_no_es_un_desempate():
    facturas = {EBANO: [_factura(4776, date(2026, 8, 26), 188750, EBANO)]}
    mov = _abono(1, date(2026, 8, 31), 188750, EBANO)

    assert buscar_calce(mov, facturas, {EBANO: 7.0})["desempate"] is None


def test_desempate_determinista_cuando_los_dos_puntuan_igual():
    """Empate exacto en la distancia al promedio -> gana la más antigua."""
    vieja = _factura(1, date(2026, 8, 21), 100000, EBANO)
    nueva = _factura(2, date(2026, 8, 31), 100000, EBANO)
    abono = date(2026, 8, 26)  # 5 días de una, 5 de la otra

    elegido, metodo = desempatar([[nueva], [vieja]], abono, 999.0)

    assert elegido[0]["folio"] == 1
    assert metodo == "patron_pago"


# ------------------------------------------- Una factura no se paga dos veces

def test_dos_abonos_iguales_no_se_pegan_a_la_misma_factura():
    """Las hermanas facturan el mismo día por el mismo monto y pagan juntas.

    Con el calce cruzado, dos abonos de $310.002 podían quedar los dos pegados
    al folio 4805. El segundo tiene que caer en revisión manual: una fecha_pago
    inventada es peor que un pendiente visible.
    """
    facturas = {A_Y_C: [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)]}
    movimientos = [_abono(1056, date(2026, 11, 12), 310002, A_Y_C),
                   _abono(1057, date(2026, 11, 12), 310002, INVERSIONES)]

    exactos, sin_match, sin_cliente = analizar(movimientos, facturas)

    assert len(exactos) == 1
    assert exactos[0][0]["id"] == 1056
    assert [mov["id"] for mov, _ in sin_match] == [1057]
    assert sin_cliente == []


def test_analizar_no_toca_las_facturas_que_recibe():
    """La bolsa de facturas del llamador no se consume: `analizar` solo lee."""
    facturas = {A_Y_C: [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)]}
    analizar([_abono(1056, date(2026, 11, 12), 310002, A_Y_C)], facturas)

    assert [f["folio"] for f in facturas[A_Y_C]] == [4805]


def test_abono_sin_facturas_del_grupo_queda_sin_cliente():
    facturas = {A_Y_C: [_factura(4805, date(2026, 10, 8), 310002, A_Y_C)]}
    exactos, sin_match, sin_cliente = analizar(
        [_abono(1, date(2026, 11, 12), 50000, MARINA)], facturas)

    assert exactos == [] and sin_match == []
    assert [m["id"] for m in sin_cliente] == [1]


# ------------------------------------- Nadie paga una factura que no existe

def test_no_calza_una_factura_emitida_despues_del_abono():
    """La bolsa de abonos sin conciliar arranca en enero de 2024.

    Sin esta guarda, un abono de agosto calzaba con una factura de noviembre y
    la dejaba con fecha_pago anterior a su propia emision. En la simulación del
    2026-11-30 los 13 calces propuestos eran todos de ese tipo.
    """
    facturas = {EBANO: [_factura(4836, date(2026, 11, 11), 100000, EBANO)]}
    mov = _abono(1, date(2026, 8, 3), 100000, EBANO)

    assert buscar_calce(mov, facturas, {}) is None


def test_el_abono_del_mismo_dia_de_la_emision_si_calza():
    """El limite es inclusivo: hay clientes que pagan contra entrega."""
    facturas = {EBANO: [_factura(4836, date(2026, 11, 11), 100000, EBANO)]}
    mov = _abono(1, date(2026, 11, 11), 100000, EBANO)

    assert [f["folio"] for f in buscar_calce(mov, facturas, {})["facturas"]] == [4836]


def test_la_factura_futura_no_desaparece_del_reporte():
    """Va a revision manual, no a 'sin facturas pendientes': el abono existe."""
    facturas = {EBANO: [_factura(4836, date(2026, 11, 11), 100000, EBANO)]}
    exactos, sin_match, sin_cliente = analizar(
        [_abono(1, date(2026, 8, 3), 100000, EBANO)], facturas)

    assert exactos == [] and sin_cliente == []
    assert [f["folio"] for f in sin_match[0][1]] == [4836]
