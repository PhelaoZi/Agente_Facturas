"""La entrega semanal se prepara en disco sin consultar PostgreSQL."""
from scripts import cobranza_semanal


def _datos(*folios):
    return {"cobro": [{"nombre": "CLIENTE", "facturas": [
        {"folio": folio} for folio in folios
    ]}] if folios else [], "cobro_facturas": len(folios)}


def test_una_nueva_entrega_excluye_los_pdf_de_la_anterior(tmp_path, monkeypatch):
    def generar(folio, destino, cliente):
        ruta = destino / f"Factura {folio}.pdf"
        ruta.write_bytes(b"%PDF")
        return ruta, None

    monkeypatch.setattr(cobranza_semanal, "generar", generar)
    manual = tmp_path / "Comprobante.pdf"
    manual.write_bytes(b"manual")
    primera, _, _ = cobranza_semanal.preparar_entrega(tmp_path, _datos(4805, 4823))
    vigente, _, _ = cobranza_semanal.preparar_entrega(tmp_path, _datos(4823))
    assert vigente.parent != primera.parent
    assert {p.name for p in vigente.parent.glob("*.pdf")} == {"Factura 4823.pdf"}
    assert manual.read_bytes() == b"manual"


def test_semana_sin_vencidas_cuenta_con_pagina_y_sin_pdf(tmp_path):
    ruta, hechos, fallidos = cobranza_semanal.preparar_entrega(tmp_path / "nueva", _datos())
    assert ruta.is_file()
    assert not hechos and not fallidos
    assert list(ruta.parent.glob("*.pdf")) == []


def test_un_folio_fallido_se_informa_en_la_pagina(tmp_path, monkeypatch):
    def generar(folio, destino, cliente):
        (destino / f"Factura {folio}.pdf").write_bytes(b"PDF sin verificar")
        raise ValueError("Timbre faltante")

    monkeypatch.setattr(cobranza_semanal, "generar", generar)
    ruta, hechos, fallidos = cobranza_semanal.preparar_entrega(tmp_path, _datos(4823))
    assert hechos == []
    assert fallidos == [(4823, "Timbre faltante")]
    assert '"pdf_faltantes": [4823]' in ruta.read_text(encoding="utf-8")
    assert list(ruta.parent.glob("*.pdf")) == []
