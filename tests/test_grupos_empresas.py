# -*- coding: utf-8 -*-
"""Los RUT que se pagan facturas entre sí.

Lo que protege este archivo es que la lista se declare y no se deduzca: un RUT
de más acá marca como pagada una factura que nadie pagó, y esa factura
desaparece de la cobranza sin que nadie lo note.
"""
import pytest

from app.negocio import grupos_empresas as ge

AYC         = "76364354-9"   # A & C Servicios Gastronómicos
INVERSIONES = "76701686-7"   # Inversiones y Servicios Gastronómicos
AMADEUS     = "77166721-K"   # Neurogastronómica Amadeus
ARELLANO    = "12469535-K"   # Carlos Arellano, dueño, paga de su cuenta personal


@pytest.mark.parametrize("rut,hermano", [
    (AYC, INVERSIONES),
    (INVERSIONES, AYC),
    (AMADEUS, ARELLANO),
    (ARELLANO, AMADEUS),
])
def test_cada_rut_declarado_encuentra_a_su_par(rut, hermano):
    assert ge.ruts_hermanos(rut) == (hermano,)


def test_el_duenio_que_paga_por_su_local_tambien_es_un_grupo():
    """No son dos empresas, pero para el banco es otro RUT y el problema es el
    mismo: el abono de Arellano no calzaba con la factura de Amadeus."""
    assert ge.grupo_de(ARELLANO) == ge.grupo_de(AMADEUS) == "Amadeus"


@pytest.mark.parametrize("rut", [
    "77352780-6",   # Ébano, paga siempre con su propio RUT
    "76714223-4",   # Le Bistrot
    "13433031-7",   # el RUT personal de Christian
    "",
    None,
])
def test_un_rut_no_declarado_no_tiene_hermanos(rut):
    assert ge.grupo_de(rut) is None
    assert ge.ruts_hermanos(rut) == ()


def test_ningun_rut_esta_en_dos_grupos():
    """Si uno apareciera dos veces, _indice() se quedaría con el último y el
    calce dependería del orden del diccionario."""
    todos = [rut for ruts in ge.GRUPOS.values() for rut in ruts]
    assert len(todos) == len(set(todos))


def test_los_ruts_van_en_formato_canonico():
    """Con guión, sin puntos y con la K en mayúscula: así los normaliza el
    conciliador antes de buscar."""
    for ruts in ge.GRUPOS.values():
        for rut in ruts:
            assert rut == rut.strip().upper()
            assert "-" in rut and "." not in rut
