# tests/test_sii_compras.py
"""Lo que la skill sii-compras calcula sin navegador (scripts/sii_compras.py).

El SII entrega como máximo 20 documentos por descarga XML: con más devuelve
"Error al contribuyente" y la pestaña se cuelga (visto el 2026-11-29). La
estrategia de Christian es bajar semana por semana, de lunes a domingo.
"""
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import sii_compras as sii


# ─── Semanas ──────────────────────────────────────────────────────────────────

def test_corta_el_rango_en_semanas_de_lunes_a_domingo():
    semanas = sii.semanas(date(2026, 7, 24), date(2026, 8, 9))
    assert semanas == [
        (date(2026, 7, 24), date(2026, 7, 26)),    # viernes a domingo: el resto
        (date(2026, 7, 27), date(2026, 8, 2)),
        (date(2026, 8, 3), date(2026, 8, 9)),
    ]


def test_la_ultima_semana_se_corta_en_la_fecha_hasta():
    assert sii.semanas(date(2026, 11, 23), date(2026, 11, 25)) == [
        (date(2026, 11, 23), date(2026, 11, 25))]


def test_un_rango_vacio_no_da_semanas():
    assert sii.semanas(date(2026, 11, 30), date(2026, 11, 29)) == []


def test_desde_sugerido_repasa_la_ultima_semana_ya_cargada():
    """Una factura emitida antes de la última carga puede llegar al SII
    después: partir justo al día siguiente la dejaría fuera para siempre.
    Recargar es inofensivo (gastos únicos por folio+RUT, precios que solo
    avanzan con una factura igual o más nueva)."""
    assert sii.desde_sugerido(date(2026, 7, 23)) == date(2026, 7, 16)


# ─── URLs del SII ─────────────────────────────────────────────────────────────

def test_url_de_descarga_lleva_rango_y_tipo():
    url = sii.url_descarga(date(2026, 7, 27), date(2026, 8, 2), 33)
    assert url.startswith("https://www1.sii.cl/cgi-bin/Portal001/mipeDownLoad.cgi?")
    assert "FEC_DESDE=2026-07-27" in url and "FEC_HASTA=2026-08-02" in url
    assert "TPO_DOC=33" in url and "DOWNLOAD=XML" in url


def test_url_de_lista_lleva_la_pagina():
    url = sii.url_lista(date(2026, 7, 24), date(2026, 11, 29), 34, pagina=2)
    assert "mipeAdminDocsRcp.cgi" in url and "NUM_PAG=2" in url and "TPO_DOC=34" in url


def test_solo_se_descargan_facturas_y_exentas():
    """La guía (52) no es una compra: bajarla solo agrega ruido."""
    assert sii.TIPOS_A_DESCARGAR == (33, 34)


# ─── Descargas ────────────────────────────────────────────────────────────────

def test_mover_trae_solo_los_xml_recientes_del_sii(tmp_path):
    descargas, destino = tmp_path / "Downloads", tmp_path / "facturas-compras"
    descargas.mkdir(); destino.mkdir()
    nuevo = descargas / "DTE_DOWN763080122026-11-29 (3).xml"
    viejo = descargas / "DTE_DOWN763080122026-11-28.xml"
    otro = descargas / "cartola.xls"
    for f in (nuevo, viejo, otro):
        f.write_bytes(b"<x/>")
    hace_un_dia = time.time() - 86_400
    os.utime(viejo, (hace_un_dia, hace_un_dia))

    movidos = sii.mover_descargas(descargas, destino, minutos=60)

    assert [m.name for m in movidos] == [nuevo.name]
    assert (destino / nuevo.name).exists() and not nuevo.exists()
    assert viejo.exists() and otro.exists()


def test_mover_no_pisa_un_archivo_que_ya_esta(tmp_path):
    descargas, destino = tmp_path / "Downloads", tmp_path / "facturas-compras"
    descargas.mkdir(); destino.mkdir()
    (destino / "DTE_DOWN763080122026-11-29.xml").write_bytes(b"<viejo/>")
    (descargas / "DTE_DOWN763080122026-11-29.xml").write_bytes(b"<nuevo/>")

    [movido] = sii.mover_descargas(descargas, destino, minutos=60)

    assert movido.name == "DTE_DOWN763080122026-11-29 (sii 2).xml"
    assert (destino / "DTE_DOWN763080122026-11-29.xml").read_bytes() == b"<viejo/>"


# ─── Revisión antes de cargar ─────────────────────────────────────────────────

def _dte(rut, tipo="33", folio="1", fecha="2026-11-20", items=("Malta",)):
    return {"rut_emisor": rut, "razon_social": f"Proveedor {rut}", "tipo_dte": tipo,
            "folio": folio, "fecha": fecha, "monto_total": 1190,
            "items": [{"nombre": n} for n in items]}


def test_avisa_los_proveedores_que_el_importador_saltaria():
    conocidos = {"77755083-7"}
    dtes = [_dte("77755083-7"), _dte("99999999-9", items=("Emergencia en chiller",)),
            _dte("99999999-9", folio="2")]

    nuevos = sii.proveedores_sin_clasificar(dtes, conocidos)

    assert list(nuevos) == ["99999999-9"]
    assert nuevos["99999999-9"]["documentos"] == 2
    assert "Emergencia en chiller" in nuevos["99999999-9"]["items"]


def test_detecta_folios_repetidos_entre_descargas():
    """Dos descargas que se pisan en fechas traerían la misma factura dos veces."""
    dtes = [_dte("1-9", folio="10"), _dte("1-9", folio="10"), _dte("1-9", folio="11")]
    assert sii.folios_repetidos(dtes) == [("1-9", "10")]
