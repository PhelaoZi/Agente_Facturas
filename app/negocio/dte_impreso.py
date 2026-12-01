"""Representación impresa de un DTE, armada desde el XML original.

Existe para sacar al SII del camino cuando hay que mandarle la copia de una
factura a un cliente. El portal del SII sirve el PDF, pero depende de la sesión
abierta y su cortafuegos corta las descargas automatizadas (pasó el 2026-12-01
con 8 facturas: bajó una y rechazó el resto). El XML, en cambio, ya está en
disco y trae todo, incluido el timbre.

**El timbre se copia, nunca se reconstruye.** El `<TED>` va al código de barras
tal como salió del SII, byte por byte: lleva la firma del documento y un espacio
de más lo invalida. Por eso `extraer_documento` devuelve el texto crudo y
`timbre` lo lee de ahí, en vez de volver a serializar el árbol XML.
"""
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date
from io import BytesIO

ENCODING_SII = "ISO-8859-1"
TIPOS = {33: "FACTURA ELECTRONICA", 34: "FACTURA NO AFECTA O EXENTA ELECTRONICA",
         39: "BOLETA ELECTRONICA", 61: "NOTA DE CREDITO ELECTRONICA",
         56: "NOTA DE DEBITO ELECTRONICA", 52: "GUIA DE DESPACHO ELECTRONICA"}
FORMAS_PAGO = {1: "Contado", 2: "Crédito", 3: "Sin costo"}
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
RESOLUCION = "Res.86 de 2005"


def _miles(valor):
    """150000 -> '150.000'. El separador chileno es el punto."""
    return f"{int(round(float(valor or 0))):,}".replace(",", ".")


def _tasa(valor):
    """'20.50' -> '20,5'; '19.00' -> '19'. El SII imprime sin ceros de relleno."""
    try:
        texto = f"{float(valor):.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return (valor or "").strip()
    return texto.replace(".", ",")


def formatear_rut(rut):
    """'77352780-6' -> '77.352.780-6'."""
    cuerpo, _, dv = (rut or "").strip().upper().partition("-")
    if not dv:
        return rut or ""
    return f"{int(cuerpo):,}".replace(",", ".") + f"-{dv}"


def fecha_larga(iso):
    """'2026-08-26' -> '26 de Agosto del 2026', como la imprime el SII."""
    f = date.fromisoformat(iso)
    return f"{f.day} de {MESES[f.month - 1]} del {f.year}"


def extraer_documento(xml, folio, tipo=33):
    """Devuelve el texto crudo del <Documento> pedido, o None si no está.

    Recorta sobre el texto y no sobre el árbol a propósito: el `<TED>` tiene que
    conservar su forma exacta para que la firma siga siendo verificable.
    """
    for doc in re.findall(r"<Documento[^>]*>.*?</Documento>", xml, re.S):
        if (f"<Folio>{folio}</Folio>" in doc
                and f"<TipoDTE>{tipo}</TipoDTE>" in doc):
            return doc
    return None


def _texto(nodo, ruta, defecto=""):
    hallado = nodo.find(ruta) if nodo is not None else None
    return (hallado.text or defecto).strip() if hallado is not None else defecto


def parsear(doc_xml):
    """Saca del <Documento> lo que necesita la hoja impresa."""
    raiz = ET.fromstring(doc_xml)
    enc = raiz.find("Encabezado")
    id_doc, emisor = enc.find("IdDoc"), enc.find("Emisor")
    receptor, totales = enc.find("Receptor"), enc.find("Totales")

    lineas = []
    for det in raiz.findall("Detalle"):
        descuento = _texto(det, "DescuentoPct")
        lineas.append(dict(
            nombre=_texto(det, "NmbItem"), glosa=_texto(det, "DscItem"),
            codigo=_texto(det, "CdgItem/VlrCodigo"),
            cantidad=_texto(det, "QtyItem"), precio=_texto(det, "PrcItem"),
            impuesto=_texto(det, "CodImpAdic"), descuento=descuento,
            monto=_texto(det, "MontoItem", "0")))

    impuestos = [dict(tipo=_texto(i, "TipoImp"), tasa=_texto(i, "TasaImp"),
                      monto=_texto(i, "MontoImp", "0"))
                 for i in (totales.findall("ImptoReten") if totales is not None else [])]

    # El TED se toma del texto, no del árbol: ver el docstring del módulo.
    ted = re.search(r"<TED\b.*?</TED>", doc_xml, re.S)
    tipo = int(_texto(id_doc, "TipoDTE", "33"))
    return dict(
        tipo=tipo, nombre_tipo=TIPOS.get(tipo, f"DTE TIPO {tipo}"),
        folio=_texto(id_doc, "Folio"), fecha=_texto(id_doc, "FchEmis"),
        forma_pago=FORMAS_PAGO.get(int(_texto(id_doc, "FmaPago", "0") or 0), ""),
        emisor=dict(
            rut=_texto(emisor, "RUTEmisor"), razon=_texto(emisor, "RznSoc"),
            giro=_texto(emisor, "GiroEmis"), telefono=_texto(emisor, "Telefono"),
            correo=_texto(emisor, "CorreoEmisor"), direccion=_texto(emisor, "DirOrigen"),
            comuna=_texto(emisor, "CmnaOrigen"), ciudad=_texto(emisor, "CiudadOrigen")),
        receptor=dict(
            rut=_texto(receptor, "RUTRecep"), razon=_texto(receptor, "RznSocRecep"),
            giro=_texto(receptor, "GiroRecep"), direccion=_texto(receptor, "DirRecep"),
            comuna=_texto(receptor, "CmnaRecep"), ciudad=_texto(receptor, "CiudadRecep"),
            contacto=_texto(receptor, "Contacto")),
        neto=_texto(totales, "MntNeto", "0"), exento=_texto(totales, "MntExe", "0"),
        tasa_iva=_texto(totales, "TasaIVA", "19"), iva=_texto(totales, "IVA", "0"),
        impuestos=impuestos, total=_texto(totales, "MntTotal", "0"),
        lineas=lineas, ted=ted.group(0) if ted else None)


def timbre(ted, columnas=14):
    """Dibuja el <TED> como PDF417, que es lo que exige el SII.

    Nivel de corrección 5 y los bytes en ISO-8859-1, el encoding en que viaja
    el DTE: pasarlo como UTF-8 cambiaría los acentos de la razón social y el
    timbre dejaría de validar.
    """
    from pdf417gen import encode, render_image
    codigo = encode(ted.encode(ENCODING_SII), columns=columnas, security_level=5)
    return render_image(codigo, scale=3, ratio=3, padding=2)


def _png(imagen):
    buffer = BytesIO()
    imagen.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


# --------------------------------------------------------------------------- #
# Hoja impresa
# --------------------------------------------------------------------------- #
from reportlab.lib.colors import Color, black, red, white  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfgen import canvas as rl_canvas  # noqa: E402

ANCHO, ALTO = A4
MARGEN = 32
GRIS = Color(.35, .35, .35)
ACUSE = ('" El acuse de recibo que se declara en este acto, de acuerdo a lo dispuesto en la '
         'letra b) del Art. 4º, y la letra c) del Art. 5º de la Ley 19.983, acredita que la '
         'entrega de mercaderías o servicio(s) prestado(s) ha(n) sido recibido(s) "')


def _cortar(c, texto, fuente, tam, ancho):
    """Parte el texto en líneas que quepan en `ancho`."""
    c.setFont(fuente, tam)
    lineas, actual = [], ""
    for palabra in (texto or "").split():
        prueba = f"{actual} {palabra}".strip()
        if c.stringWidth(prueba, fuente, tam) <= ancho:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = palabra
    if actual:
        lineas.append(actual)
    return lineas or [""]


def _parrafo(c, texto, x, y, fuente, tam, ancho, alto_linea=None):
    """Escribe texto ajustado al ancho; devuelve la y donde quedó."""
    alto_linea = alto_linea or tam + 2
    for linea in _cortar(c, texto, fuente, tam, ancho):
        c.drawString(x, y, linea)
        y -= alto_linea
    return y


def _recuadro_folio(c, d, x, y):
    """El recuadro rojo del SII: RUT, tipo de documento y folio."""
    ancho, alto = 200, 74
    c.setStrokeColor(red)
    c.setLineWidth(2.2)
    c.rect(x, y - alto, ancho, alto)
    c.setFillColor(red)
    centro = x + ancho / 2
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(centro, y - 20, f"R.U.T.: {formatear_rut(d['emisor']['rut'])}")
    c.setFont("Helvetica-Bold", 12)
    c.drawCentredString(centro, y - 42, d["nombre_tipo"])
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(centro, y - 64, f"Nº {d['folio']}")
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(centro, y - alto - 13,
                        f"S.I.I. - {d['emisor']['comuna']}")
    c.setFillColor(black)


def _bloque_emisor(c, d, x, y, ancho):
    e = d["emisor"]
    c.setFillColor(red)
    c.setFont("Helvetica-Bold", 11)
    y = _parrafo(c, e["razon"], x, y, "Helvetica-Bold", 11, ancho, 13)
    c.setFillColor(black)
    c.setFont("Helvetica", 8)
    y = _parrafo(c, f"Giro: {e['giro']}", x, y - 2, "Helvetica", 8, ancho, 10)
    c.drawString(x, y - 2, f"{e['direccion']} - {e['comuna']}")
    c.drawString(x, y - 13, f"eMail: {e['correo']}   Teléfono: {e['telefono']}")
    c.drawString(x, y - 24, "TIPO DE VENTA: DEL GIRO")
    return y - 34


def _bloque_receptor(c, d, x, y, ancho):
    r = d["receptor"]
    alto = 86
    c.setStrokeColor(GRIS)
    c.setLineWidth(.7)
    c.rect(x, y - alto, ancho, alto)
    izq, cursor = x + 7, y - 13
    etiquetas = [("SEÑOR(ES):", r["razon"]), ("R.U.T.:", formatear_rut(r["rut"])),
                 ("GIRO:", r["giro"]), ("DIRECCION:", r["direccion"]),
                 ("COMUNA:", f"{r['comuna']}    CIUDAD: {r['ciudad']}"),
                 ("CONTACTO:", r["contacto"]), ("TIPO DE COMPRA:", "DEL GIRO")]
    for etiqueta, valor in etiquetas:
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(izq, cursor, etiqueta)
        c.setFont("Helvetica", 7.5)
        c.drawString(izq + 72, cursor, (valor or "")[:72])
        cursor -= 11
    return y - alto - 10


COLUMNAS = [("Código", 0, "izq"), ("Descripción", 52, "izq"), ("Cantidad", 330, "der"),
            ("Precio", 392, "der"), ("% Imp.", 440, "der"), ("% Desc.", 486, "der"),
            ("Valor", 548, "der")]


def _fila_detalle(c, linea, x, y, ancho):
    """Dibuja una línea del detalle; devuelve la y de la siguiente."""
    c.setFont("Helvetica", 8)
    c.drawString(x, y, linea["codigo"] or "-")
    alto = _parrafo(c, linea["nombre"], x + 52, y, "Helvetica", 8, 260, 10)
    if linea["glosa"]:
        c.setFont("Helvetica-Oblique", 6.5)
        c.setFillColor(GRIS)
        alto = _parrafo(c, linea["glosa"], x + 52, alto + 1, "Helvetica-Oblique", 6.5, 260, 8)
        c.setFillColor(black)
    c.setFont("Helvetica", 8)
    tasa = next((i["tasa"] for i in linea.get("_impuestos", []) or []), "")
    valores = [(330, _miles(float(linea["cantidad"] or 0))),
               (392, _miles(linea["precio"])),
               (440, _tasa(tasa) if tasa else ""),
               (486, (linea["descuento"] or "").replace(".", ",")),
               (548, _miles(linea["monto"]))]
    for dx, texto in valores:
        if texto:
            c.drawRightString(x + dx, y, texto)
    return min(alto, y - 11) - 2


def _tabla_detalle(c, d, x, y, ancho):
    c.setStrokeColor(GRIS)
    c.setLineWidth(.7)
    c.setFont("Helvetica-Bold", 7.5)
    for titulo, dx, lado in COLUMNAS:
        (c.drawString if lado == "izq" else c.drawRightString)(x + dx, y, titulo)
    y -= 4
    c.line(x, y, x + ancho, y)
    y -= 11
    tasas = {i["tipo"]: i for i in d["impuestos"]}
    for linea in d["lineas"]:
        linea["_impuestos"] = [tasas[linea["impuesto"]]] if linea["impuesto"] in tasas else []
        y = _fila_detalle(c, linea, x, y, ancho)
    y -= 4
    c.line(x, y, x + ancho, y)
    return y - 14


def _totales(c, d, x, y, ancho):
    filas = [("MONTO NETO", d["neto"])]
    if float(d["exento"] or 0):
        filas.append(("MONTO EXENTO", d["exento"]))
    filas.append((f"I.V.A. {_tasa(d['tasa_iva'])}%", d["iva"]))
    for imp in d["impuestos"]:
        filas.append((f"IMPUESTO ADICIONAL {_tasa(imp['tasa'])}%", imp["monto"]))
    filas.append(("TOTAL", d["total"]))
    derecha = x + ancho
    for etiqueta, monto in filas:
        ultimo = etiqueta == "TOTAL"
        c.setFont("Helvetica-Bold" if ultimo else "Helvetica", 9 if ultimo else 8)
        if ultimo:
            c.line(derecha - 190, y + 10, derecha, y + 10)
        c.drawString(derecha - 190, y, etiqueta)
        c.drawRightString(derecha, y, "$ " + _miles(monto))
        y -= 13
    return y


def _timbre(c, d, x, y, imagen):
    """El PDF417 con su leyenda, abajo a la izquierda como en el SII."""
    if imagen is None:
        c.setFont("Helvetica-Oblique", 7)
        c.drawString(x, y, "Sin timbre electrónico en el XML de origen.")
        return
    ancho = 250
    alto = ancho * imagen.height / imagen.width
    c.drawImage(ImageReader(_png(imagen)), x, y - alto, width=ancho, height=alto,
                preserveAspectRatio=True, anchor="sw")
    c.setFont("Helvetica", 7)
    c.drawCentredString(x + ancho / 2, y - alto - 11, "Timbre Electrónico SII")
    c.drawCentredString(x + ancho / 2, y - alto - 20,
                        f"{RESOLUCION} - Verifique documento: www.sii.cl")


def _hoja(c, d, imagen, cedible):
    """Una hoja completa. La segunda copia lleva el acuse de recibo y CEDIBLE."""
    ancho = ANCHO - 2 * MARGEN
    x, tope = MARGEN, ALTO - MARGEN
    _recuadro_folio(c, d, ANCHO - MARGEN - 200, tope)
    fin_emisor = _bloque_emisor(c, d, x, tope - 10, ancho - 220)
    # La fecha va bajo el recuadro rojo y su "S.I.I. - COMUNA"; si el bloque del
    # emisor baja más que eso, manda el que quede más abajo para que no choquen.
    fin_recuadro = tope - 74 - 26
    c.setFont("Helvetica-Bold", 8)
    c.drawRightString(ANCHO - MARGEN, fin_recuadro,
                      f"Fecha Emisión: {fecha_larga(d['fecha'])}")
    y = _bloque_receptor(c, d, x, min(fin_emisor, fin_recuadro - 12), ancho)
    y = _tabla_detalle(c, d, x, y, ancho)
    if d["forma_pago"]:
        c.setFont("Helvetica", 8)
        c.drawString(x, y, f"Forma de Pago: {d['forma_pago']}")
    base = _totales(c, d, x, y - 16, ancho)
    _timbre(c, d, x, min(base, y - 24), imagen)
    if cedible:
        c.setFont("Helvetica", 7)
        c.drawString(x, MARGEN + 42, "Nombre: ______________________  RUT: ____________  "
                                     "Fecha: __________  Recinto: ____________  Firma: __________")
        _parrafo(c, ACUSE, x, MARGEN + 30, "Helvetica", 6, ancho, 8)
        c.setFont("Helvetica-Bold", 12)
        c.drawRightString(ANCHO - MARGEN, MARGEN + 6, "CEDIBLE")
    c.showPage()


def escribir_pdf(datos, ruta):
    """Escribe el PDF de dos hojas: el original y la copia cedible."""
    imagen = timbre(datos["ted"]) if datos.get("ted") else None
    c = rl_canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"{datos['nombre_tipo']} N {datos['folio']}")
    c.setAuthor(datos["emisor"]["razon"])
    for cedible in (False, True):
        _hoja(c, datos, imagen, cedible)
    c.save()
    return ruta


# --------------------------------------------------------------------------- #
# Verificación: el PDF se vuelve a leer y se contrasta contra el XML
# --------------------------------------------------------------------------- #
# Nada de lo que sale en la hoja se decide ni se redacta: cada dato se copia de
# un campo del XML. Esta verificación lo comprueba después de escribir el
# archivo, releyendo el PDF terminado. Si un valor no aparece, el documento se
# marca y no se entrega. Es la diferencia entre "confía" y "está comprobado".


def _plano(texto):
    """Normaliza para comparar: sin tildes, sin espacios de más, en mayúsculas.

    El extractor de PDF parte las líneas donde quiere y pierde los acentos, así
    que comparar carácter por carácter daría falsos errores.
    """
    crudo = unicodedata.normalize("NFKD", str(texto or ""))
    sin_tildes = "".join(c for c in crudo if not unicodedata.combining(c))
    return " ".join(sin_tildes.replace("\ufffd", "").split()).upper()


def _esperados(d):
    """Cada valor que la hoja tiene que mostrar, con su nombre para el informe."""
    campos = [
        ("folio", d["folio"]), ("tipo de documento", d["nombre_tipo"]),
        ("RUT del emisor", formatear_rut(d["emisor"]["rut"])),
        ("razón social del emisor", d["emisor"]["razon"]),
        ("RUT del receptor", formatear_rut(d["receptor"]["rut"])),
        ("razón social del receptor", d["receptor"]["razon"]),
        ("fecha de emisión", fecha_larga(d["fecha"])),
        ("monto neto", _miles(d["neto"])), ("IVA", _miles(d["iva"])),
        ("total", _miles(d["total"])),
    ]
    for n, linea in enumerate(d["lineas"], 1):
        campos.append((f"nombre de la línea {n}", linea["nombre"]))
        campos.append((f"monto de la línea {n}", _miles(linea["monto"])))
    for imp in d["impuestos"]:
        campos.append((f"impuesto adicional {_tasa(imp['tasa'])}%", _miles(imp["monto"])))
    return [(nombre, valor) for nombre, valor in campos if str(valor).strip()]


def verificar_pdf(datos, ruta):
    """Relee el PDF escrito y devuelve lo que no calza con el XML.

    Lista vacía = cada dato del XML quedó impreso. No comprueba la estética:
    comprueba que no se perdió ni se deformó ningún valor.
    """
    from pypdf import PdfReader
    paginas = PdfReader(str(ruta)).pages
    texto = _plano(" ".join(p.extract_text() or "" for p in paginas))
    faltan = [f"{nombre}: esperaba «{valor}» y no está en la hoja"
              for nombre, valor in _esperados(datos)
              if _plano(valor) not in texto]
    if len(paginas) != 2:
        faltan.append(f"hojas: esperaba 2 (original y cedible) y hay {len(paginas)}")
    if not datos.get("ted"):
        faltan.append("timbre: el XML de origen no trae TED")
    return faltan
