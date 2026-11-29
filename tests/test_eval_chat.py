# tests/test_eval_chat.py
"""Corrector del set de evaluación del chat (scripts/eval_chat.py).

El eval en sí gasta tokens y no corre en la suite; lo que se prueba acá es que
el corrector reconozca una cifra correcta escrita de las formas en que un
modelo la escribe, y que no dé por buena una cifra equivocada.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import eval_chat


def test_reconoce_el_monto_con_puntos_de_miles():
    assert eval_chat.contiene_monto("El histórico es $113.013.363 neto de NC.", 113_013_363)


def test_reconoce_el_monto_en_millones():
    assert eval_chat.contiene_monto("Vendiste unos 113,0 millones en total.", 113_013_363)


def test_reconoce_el_monto_con_comas_al_estilo_ingles():
    assert eval_chat.contiene_monto("Total: 113,013,363 CLP", 113_013_363)


def test_no_acepta_una_cifra_equivocada():
    """$33.205.652 fue la respuesta real del bug de agosto: 2026 en vez del
    histórico. Un corrector que la aceptara no serviría para nada."""
    assert not eval_chat.contiene_monto("Llevas $33.205.652 vendidos.", 113_013_363)


def test_no_confunde_un_folio_con_un_monto():
    assert not eval_chat.contiene_monto("La factura 4785 está pagada.", 4_391_078)


def test_reconoce_un_nombre_sin_importar_mayusculas_ni_tildes():
    assert eval_chat.contiene_texto("El mejor cliente es A & C Servicios.", "A & C SERVICIOS")


def test_acepta_el_nombre_sin_el_tipo_de_sociedad():
    """Un modelo escribe "A & C Servicios Gastronómicos", no la razón social
    entera con su LIMITADA."""
    assert eval_chat.contiene_texto("Tu mejor cliente es A & C Servicios Gastronómicos.",
                                    "A & C SERVICIOS GASTRONOMICOS LIMITADA")


def test_reconoce_un_conteo_exacto():
    assert eval_chat.contiene_entero("VDT tiene 5 facturas pendientes.", 5)
    assert not eval_chat.contiene_entero("VDT tiene 15 facturas pendientes.", 5)
