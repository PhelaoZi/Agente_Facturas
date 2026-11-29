# tests/test_sync_compras_guias.py
"""Las guías de despacho (tipo 52) no son compras.

Una guía acompaña la mercadería; la compra la registra la factura que llega
después y que suele referenciar a esa guía. Contar las dos duplica el gasto.
Entre jul y nov de 2026 llegaron 14 guías junto a 100 facturas. El filtro va en
`parse_contenido`, que comparten la CLI y el importador del dashboard.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import sync_compras


def _documento(tipo, folio):
    return f"""<DTE><Documento><Encabezado>
      <IdDoc><TipoDTE>{tipo}</TipoDTE><Folio>{folio}</Folio><FchEmis>2026-11-20</FchEmis></IdDoc>
      <Emisor><RUTEmisor>77755083-7</RUTEmisor><RznSoc>BUCAREST SPA</RznSoc></Emisor>
      <Totales><MntNeto>1000</MntNeto><MntTotal>1190</MntTotal></Totales>
    </Encabezado><Detalle><NmbItem>Malta</NmbItem><QtyItem>1</QtyItem>
      <PrcItem>1000</PrcItem><MontoItem>1000</MontoItem></Detalle></Documento></DTE>"""


def _xml(*documentos):
    return ('<?xml version="1.0" encoding="ISO-8859-1"?><SetDTE>'
            + "".join(documentos) + "</SetDTE>").encode("iso-8859-1")


def test_la_guia_de_despacho_no_se_procesa_como_compra():
    dtes = sync_compras.parse_contenido(_xml(_documento(52, 1390), _documento(33, 1530)))
    assert [(d["tipo_dte"], d["folio"]) for d in dtes] == [("33", "1530")]


def test_facturas_y_exentas_siguen_pasando():
    dtes = sync_compras.parse_contenido(_xml(_documento(33, 1), _documento(34, 2)))
    assert [d["tipo_dte"] for d in dtes] == ["33", "34"]
