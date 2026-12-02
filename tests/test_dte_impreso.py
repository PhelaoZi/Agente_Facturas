"""La representación impresa que se arma desde el XML del DTE.

Lo que más importa aquí es que el timbre viaje intacto: es la firma del SII y
cualquier cambio —un espacio, un acento reencodeado— lo invalida.
"""
from datetime import date

import pytest

from app.negocio import dte_impreso as di
from scripts.generar_pdf_dte import nombre_archivo


def test_cobranza_copia_el_pdf_original_sin_regenerarlo(tmp_path, monkeypatch):
    from scripts import generar_pdf_dte as gen

    monkeypatch.setattr(gen, "ARCHIVO_PDF_SII", tmp_path / "archivo")
    monkeypatch.setattr(gen, "buscar_xml", lambda *a: (XML_SOLO_DOC, tmp_path / "x.xml"))
    datos = di.parsear(XML_SOLO_DOC)
    carpeta = gen.ARCHIVO_PDF_SII / datos["fecha"][:4] / datos["fecha"][5:7]
    carpeta.mkdir(parents=True)
    original = carpeta / f"Factura {datos['folio']} - Ebano.pdf"
    di.escribir_pdf(datos, original)
    monkeypatch.setattr(di, "escribir_pdf", lambda *a: pytest.fail("Ya hay PDF archivado"))

    salida, origen = gen.generar(int(datos["folio"]), tmp_path)
    assert salida.read_bytes() == original.read_bytes()
    assert origen == original

# Un DTE mínimo con la misma forma que los del SII: sin namespace, con el TED
# escrito en una sola línea y con acento en la razón social del receptor.
TED = ('<TED version="1.0"><DD><RE>76308012-9</RE><TD>33</TD><F>4776</F>'
       '<FE>2026-08-26</FE><RR>77352780-6</RR><RSR>ÑUÑOA CAFÉ LTDA</RSR>'
       '<MNT>188750</MNT><IT1>Barril 30L Stout Cafe</IT1></DD>'
       '<FRMT algoritmo="SHA1withRSA">q5acGz1TxVv5r6p780vkVxFJBXZQ</FRMT></TED>')

XML = f"""<?xml version="1.0" encoding="ISO-8859-1"?>
<SetDTE><DTE version="1.0">
<Documento ID="MiPE76308012-1">
  <Encabezado>
    <IdDoc><TipoDTE>33</TipoDTE><Folio>4776</Folio><FchEmis>2026-08-26</FchEmis>
      <FmaPago>2</FmaPago></IdDoc>
    <Emisor><RUTEmisor>76308012-9</RUTEmisor>
      <RznSoc>ELABORADORA Y COMERCIALIZADORA VINTAGE SPA</RznSoc>
      <GiroEmis>ELABORAR CERVEZA</GiroEmis><Telefono>0 0</Telefono>
      <CorreoEmisor>cdelafue31@gmail.com</CorreoEmisor>
      <DirOrigen>RAUL MASSONE 3085</DirOrigen><CmnaOrigen>MAIPU</CmnaOrigen>
      <CiudadOrigen>SANTIAGO</CiudadOrigen></Emisor>
    <Receptor><RUTRecep>77352780-6</RUTRecep><RznSocRecep>ÑUÑOA CAFÉ LTDA</RznSocRecep>
      <GiroRecep>COMIDAS</GiroRecep><DirRecep>JORGE WASHINGTON 176</DirRecep>
      <CmnaRecep>NUNOA</CmnaRecep><CiudadRecep>STGO</CiudadRecep></Receptor>
    <Totales><MntNeto>150000</MntNeto><TasaIVA>19.00</TasaIVA><IVA>28500</IVA>
      <ImptoReten><TipoImp>26</TipoImp><TasaImp>20.50</TasaImp>
        <MontoImp>10250</MontoImp></ImptoReten>
      <MntTotal>188750</MntTotal></Totales>
  </Encabezado>
  <Detalle><NroLinDet>1</NroLinDet><NmbItem>Barril 30L Stout Cafe</NmbItem>
    <DscItem>* Impuesto Adic. 20,5%</DscItem><QtyItem>2.00</QtyItem>
    <PrcItem>25000.00</PrcItem><CodImpAdic>26</CodImpAdic>
    <MontoItem>50000</MontoItem></Detalle>
  <Detalle><NroLinDet>2</NroLinDet><NmbItem>Logistica</NmbItem>
    <QtyItem>2.00</QtyItem><PrcItem>50000.00</PrcItem>
    <MontoItem>100000</MontoItem></Detalle>
{TED}
</Documento>
<Documento ID="MiPE76308012-2">
  <Encabezado><IdDoc><TipoDTE>33</TipoDTE><Folio>4777</Folio>
    <FchEmis>2026-08-27</FchEmis></IdDoc></Encabezado>
</Documento>
</DTE></SetDTE>"""


@pytest.fixture
def datos():
    return di.parsear(di.extraer_documento(XML, 4776))


# ─── El timbre ────────────────────────────────────────────────────────────────

def test_el_timbre_llega_identico_al_del_xml(datos):
    """Si el TED cambia aunque sea un carácter, la firma del SII no valida."""
    assert datos["ted"] == TED


def test_el_timbre_se_recorta_del_texto_y_no_se_reserializa():
    """ElementTree normaliza atributos y espacios; por eso no se usa para el TED."""
    doc = di.extraer_documento(XML, 4776)
    assert doc.count(TED) == 1
    assert di.parsear(doc)["ted"] in doc


def test_el_codigo_de_barras_usa_los_bytes_latin1(datos):
    """El DTE viaja en ISO-8859-1: en UTF-8 los acentos cambian de bytes."""
    imagen = di.timbre(datos["ted"])
    assert imagen.width > 0 and imagen.height > 0
    assert datos["ted"].encode(di.ENCODING_SII) != datos["ted"].encode("utf-8")


# ─── Buscar el documento ──────────────────────────────────────────────────────

def test_extraer_toma_el_folio_pedido_y_no_el_vecino():
    assert "<Folio>4776</Folio>" in di.extraer_documento(XML, 4776)
    assert "<Folio>4777</Folio>" in di.extraer_documento(XML, 4777)


def test_extraer_distingue_el_tipo_de_documento():
    assert di.extraer_documento(XML, 4776, tipo=61) is None


def test_extraer_devuelve_none_si_el_folio_no_esta():
    assert di.extraer_documento(XML, 9999) is None


# ─── Lo que se imprime ────────────────────────────────────────────────────────

def test_parsea_cabecera_y_totales(datos):
    assert datos["folio"] == "4776"
    assert datos["nombre_tipo"] == "FACTURA ELECTRONICA"
    assert datos["forma_pago"] == "Crédito"
    assert (datos["neto"], datos["iva"], datos["total"]) == ("150000", "28500", "188750")
    assert datos["impuestos"] == [{"tipo": "26", "tasa": "20.50", "monto": "10250"}]


def test_parsea_las_dos_lineas_con_su_glosa(datos):
    assert [l["nombre"] for l in datos["lineas"]] == ["Barril 30L Stout Cafe", "Logistica"]
    assert datos["lineas"][0]["impuesto"] == "26"
    assert "20,5%" in datos["lineas"][0]["glosa"]
    assert datos["lineas"][1]["glosa"] == ""


def test_el_pdf_sale_con_el_original_y_la_copia_cedible(datos, tmp_path):
    ruta = di.escribir_pdf(datos, tmp_path / "f.pdf")
    contenido = ruta.read_bytes()
    assert contenido.startswith(b"%PDF")
    assert contenido.count(b"/Type /Page\n") == 2 or b"/Count 2" in contenido


# ─── Formatos chilenos ────────────────────────────────────────────────────────

@pytest.mark.parametrize("entra,sale", [("20.50", "20,5"), ("19.00", "19"),
                                        ("20.5", "20,5"), ("", "")])
def test_la_tasa_va_sin_ceros_de_relleno(entra, sale):
    assert di._tasa(entra) == sale


def test_el_rut_lleva_puntos_de_miles():
    assert di.formatear_rut("77352780-6") == "77.352.780-6"
    assert di.formatear_rut("76308012-9") == "76.308.012-9"


def test_la_fecha_se_escribe_como_la_imprime_el_sii():
    assert di.fecha_larga("2026-08-26") == "26 de Agosto del 2026"
    assert di.fecha_larga(date(2026, 12, 1).isoformat()) == "1 de Diciembre del 2026"


def test_los_montos_usan_punto_de_miles():
    assert di._miles("150000") == "150.000"
    assert di._miles(188750) == "188.750"


# ─── Nombre del archivo ───────────────────────────────────────────────────────

def test_el_nombre_del_archivo_sobrevive_a_cualquier_razon_social(datos):
    nombre = nombre_archivo(datos)
    assert nombre.startswith("Factura 4776 - ")
    assert nombre.endswith(".pdf")
    # Sin tildes ni símbolos: el archivo viaja por WhatsApp a otro teléfono.
    assert all(c.isalnum() or c in " -." for c in nombre)
    assert nombre.isascii()


def test_el_nombre_usa_el_cliente_que_se_le_pase(datos):
    assert "Ebano" in nombre_archivo(datos, "SOC COMERCIAL EBANO LIMITADA")


def test_el_nombre_no_deja_espacios_dobles(datos):
    """Quitar el "&" de "A & C" dejaba "A  C" en el nombre del archivo."""
    assert "  " not in nombre_archivo(datos, "A & C SERVICIOS GASTRONOMICOS LIMITADA")


# ─── La verificación ──────────────────────────────────────────────────────────
# Nada de la hoja se redacta ni se deduce: cada valor se copia de un campo del
# XML. Para que eso sea comprobable y no una promesa, el PDF se vuelve a leer
# después de escribirlo. Estos tests confirman que esa relectura sirve de algo:
# un verificador que nunca falla no verifica nada.

def test_un_documento_intacto_no_tiene_nada_que_reportar(datos, tmp_path):
    ruta = di.escribir_pdf(datos, tmp_path / "ok.pdf")
    assert di.verificar_pdf(datos, ruta) == []


@pytest.mark.parametrize("campo,mentira,aviso", [
    ("total", "999999", "total"),
    ("neto", "1", "monto neto"),
    ("iva", "7", "IVA"),
    ("fecha", "2026-01-05", "fecha de emisión"),
    ("folio", "9999", "folio"),
])
def test_detecta_un_valor_cambiado(datos, tmp_path, campo, mentira, aviso):
    """Se dibuja la hoja con un dato torcido y se contrasta contra el XML real."""
    di.escribir_pdf({**datos, campo: mentira}, tmp_path / "malo.pdf")
    fallas = di.verificar_pdf(datos, tmp_path / "malo.pdf")
    assert any(f.startswith(aviso) for f in fallas), fallas


def test_detecta_una_linea_de_detalle_que_falta(datos, tmp_path):
    di.escribir_pdf({**datos, "lineas": datos["lineas"][:1]}, tmp_path / "falta.pdf")
    fallas = di.verificar_pdf(datos, tmp_path / "falta.pdf")
    assert any("línea 2" in f for f in fallas), fallas


def test_detecta_el_cliente_cambiado(datos, tmp_path):
    otro = {**datos, "receptor": {**datos["receptor"], "rut": "11111111-1"}}
    di.escribir_pdf(otro, tmp_path / "otro.pdf")
    fallas = di.verificar_pdf(datos, tmp_path / "otro.pdf")
    assert any("receptor" in f for f in fallas), fallas


def test_detecta_el_impuesto_adicional_cambiado(datos, tmp_path):
    otros = {**datos, "impuestos": [{"tipo": "26", "tasa": "20.50", "monto": "5"}]}
    di.escribir_pdf(otros, tmp_path / "ila.pdf")
    fallas = di.verificar_pdf(datos, tmp_path / "ila.pdf")
    assert any("impuesto adicional" in f for f in fallas), fallas


def test_la_comparacion_ignora_tildes_y_cortes_de_linea(datos, tmp_path):
    """El extractor pierde acentos y parte líneas donde quiere: comparar crudo
    daría errores falsos en 'Crédito', 'Ñuñoa' o una glosa larga."""
    ruta = di.escribir_pdf(datos, tmp_path / "tildes.pdf")
    assert "Ñ" in datos["receptor"]["razon"]
    assert di.verificar_pdf(datos, ruta) == []


def test_el_folio_que_no_cuadra_no_queda_en_la_carpeta(datos, tmp_path, monkeypatch):
    """Un PDF que no pasa la verificación se borra: nadie debe mandarlo sin mirar."""
    from scripts import generar_pdf_dte as gen
    monkeypatch.setattr(gen, "buscar_xml", lambda *a, **k: (XML_SOLO_DOC, tmp_path / "x.xml"))
    monkeypatch.setattr(di, "verificar_pdf", lambda d, r: ["total: no calza"])
    with pytest.raises(ValueError, match="no cuadra"):
        gen.generar(4776, tmp_path)
    assert list(tmp_path.glob("*.pdf")) == []


XML_SOLO_DOC = di.extraer_documento(XML, 4776)
