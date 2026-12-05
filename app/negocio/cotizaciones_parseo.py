"""Lectura conservadora de cotizaciones recibidas por Zigurat."""

import re
import unicodedata
from datetime import date
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader

RUT_ZIGURAT = "76308012-9"
MAX_PDF = 20 * 1024 * 1024
NUMERO = r"-?\d+(?:[.,]\d+)*"
FECHA = r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}"
FECHA_TEXTO = r"\d{1,2}[- ](?:de )?[a-záéíóú]{3,11}[- ](?:de )?\d{2,4}\b"
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
RECEPTOR = re.compile(r"(?i)\b(?:elaboraci[oó]n|elaboradora)\s+y.{0,48}\bvintage\b")
RUT = r"\d{1,2}\.?\d{3}\.?\d{3}\s*-\s*[\dkK]"
PROVEEDORES = (
    ("MACC SpA", r"\bmacc\s*spa\b|insumos cerveceros prost"),
    ("Bucarest SpA", r"\bbucarest\s*spa\b"),
    ("Almacén Cervecero SpA", r"\balmac[eé]n\s*cervecero\s*spa\b"),
    ("Gecorp Ltda.", r"\bcomercializadora\s+gecorp\b|\bgecorp\s+ltda\b"),
    ("Gourmet Select Ltda.", r"\bgourmet\s+select\s+ltda\b"),
    ("Icylab SpA", r"\bicy\s*lab\s*spa\b"),
    ("Petainer Chile SpA", r"\bpetainer\s+chile\s*spa\b"),
    ("Fodor SpA", r"\bfodor\s*spa\b"),
    ("Impresora y Comercial Feyser Ltda.", r"\bfeyser\s+ltda\b"),
    ("Navarro y Cía.", r"\bnavarro\s+y\s+c[ií]a\b"),
    ("Comercial SLM Ltda.", r"\bcomercial\s+slm\s+ltda\b"),
    ("Distribuidora Dime Ltda.", r"\bdistribuidora\s+dime\s+ltda\b"),
    ("Todofermentación", r"\btodofermentaci[oó]n\s*/\s*los\s+secretos"),
    ("LyS Servicio Automotriz", r"\blys\s+servicio\s+automotriz\b"),
    ("West EIRL", r"\bwest\s+e\.?\s*i\.?\s*r\.?\s*l\.?\b"),
)


def normalizar(texto):
    sin_tildes = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in sin_tildes if not unicodedata.combining(c)).lower().split())


def _hallar(patron, texto):
    resultado = re.search(patron, texto, re.IGNORECASE)
    return resultado[1] if resultado else None


def leer_fecha(valor):
    if not valor:
        return None
    try:
        if re.fullmatch(FECHA, valor):
            dia, mes, anio = map(int, re.split(r"[/.-]", valor))
        else:
            dia, mes_texto, anio = re.split(r"[- ](?:de )?", normalizar(valor))
            dia, mes, anio = int(dia), MESES.index(mes_texto[:3]) + 1, int(anio)
            anio += 2000 if anio < 100 else 0
        return date(anio, mes, dia)
    except ValueError:
        return None


def monto(valor, formato_ingles=False):
    if valor is None:
        return None
    if formato_ingles:
        return Decimal(valor.replace(",", ""))
    return Decimal(valor.replace(".", "").replace(",", "."))


def _receptor(texto, proveedor):
    inicio = re.search(r"(?im)^[ \t]*(?:señor(?:\(es\)|es)?|facturar a|cliente\s*:)", texto)
    inicio = inicio or re.search(r"(?im)^[ \t]*raz[oó]n social\s*:\s*(?:elaboradora|elaboraci[oó]n)", texto)
    cabecera = texto[:2600]
    if inicio:
        cabecera = texto[inicio.start():inicio.start() + 980]
        cabecera = re.split(r"(?im)^\s*(?:sku|glosa|art[ií]culo|c[oó]digo|item|producto)\b", cabecera)[0]
        rut = _hallar(r"(?:R\.?\s*U\.?\s*T\.?\s*:?\s*|^|\n\s*)(" + RUT + r")", cabecera)
        if rut and re.sub(r"[\s.]", "", rut) != RUT_ZIGURAT:
            raise ValueError("Cotización para otro destinatario.")
    if re.search(r"(?i)\bbrotherwood la tienda\b", cabecera):
        raise ValueError("Cotización para otro destinatario.")
    if re.search(r"\b76\.?308\.?012\s*-\s*9\b", cabecera):
        return RUT_ZIGURAT
    if RECEPTOR.search(cabecera) or re.search(
        r"(?i)\b(?:cliente\s*:\s*(?:cervezas?\s+)?|cervezas\s+)zigurat\b", cabecera
    ):
        return None
    raise ValueError("No se pudo verificar que la cotización fuera recibida por Zigurat.")


def _proveedor(texto, remitente):
    for proveedor, patron in PROVEEDORES:
        if re.search(patron, texto, re.IGNORECASE):
            return proveedor
    if re.search(r"(?i)\bcz1\s*-\s*cotizaciones\b", texto) and remitente and (
        "navarroycia.cl" in remitente.lower() or re.search(r"(?i)producto\s+descripci[oó]n.+saldo", texto)
    ):
        return "Navarro y Cía."
    raise ValueError("Formato o proveedor pendiente de identificar.")


def _identificar(texto, proveedor):
    patron = (
        r"(?:\#\s*(EST[- ]\d+)|"
        r"(?:n[uú]mero de cotizaci[oó]n|presupuesto(?: n[uú]mero)?|cotizaci[oó]n(?: n[uú]mero)?)\s*"
        r"(?:n\s*[.º°o]+\s*)?[:#\s]*([a-z]{0,4}\d[\d.-]*)|"
        r"\bn[úu]mero\s*:\s*(\d[\d.-]*)|\bn\s*[.º°]\s*(\d[\d.-]*))"
    )
    resultado = re.search(patron, texto[:5200], re.IGNORECASE)
    folio = next((g for g in resultado.groups() if g), None) if resultado else None
    if proveedor == "Petainer Chile SpA":
        folio = _hallar(r"Preforma[^\n]*\n[^\n]*? {2,}(\d{2,})\s*$", texto) or folio
        if not folio:
            folio = _hallar(r"(?m)Preforma[^\n]*\n[^\n]*? {2,}(\d{2,})[ \t]*$", texto)
    if proveedor == "Icylab SpA":
        folio = _hallar(r"\bN\s*[º°]\s*(\d+)", texto) or folio
    if proveedor == "Todofermentación":
        folio = _hallar(r"(?m)^[ \t]*(\d{4,6}[ \t]*/[ \t]*20\d{2})[ \t]*$", texto)
    patron_fecha = FECHA + "|" + FECHA_TEXTO
    fecha = _hallar(r"\bfecha(?:[ \t]+(?:de la|emisi[oó]n|cotizaci[oó]n|presupuesto))?[^\d\n]{0,135}(" + patron_fecha + r")", texto)
    fecha = fecha or _hallar(r"\bcotizaci[oó]n[ \t]*:[ \t]*(" + FECHA + r")", texto)
    fecha = fecha or _hallar(r"(?mi)(?:^|Santiago[,;])[ \t]*(" + patron_fecha + r")\b", texto)
    if not folio or not leer_fecha(fecha):
        raise ValueError("Se requiere folio y fecha de emisión verificables.")
    return folio.upper().rstrip("."), leer_fecha(fecha)


def _vencimiento(texto):
    fecha = _hallar(r"\b(?:vencimiento|v[aá]lido hasta)[ \t:]*(" + FECHA + r")", texto)
    fecha = fecha or _hallar(r"(?m)^[^\n]*fecha cotizaci[oó]n[^\n]*vencimiento[^\n]*\n[ \t]*"
                            + FECHA + r"[ \t]+(" + FECHA + r")", texto)
    plazo = re.search(
        r"\b(?:vigencia|validez|v[aá]lida)\b[^\d\n]{0,85}"
        r"((\d{1,3})[ \t]+d[ií]as(?:[ \t]+h[aá]biles)?(?:[ \t]+desde la fecha de env[ií]o)?)\b",
        texto, re.IGNORECASE,
    )
    return leer_fecha(fecha), int(plazo[2]) if plazo else None, " ".join(plazo[1].split()).lower() if plazo else None


def _totales(texto, formato_ingles):
    # Un título dentro de una tabla también puede decir «Total». Se requiere una
    # cifra al final de la etiqueta y se priorizan los montos impresos.
    sufijo = r"[ \t]*(?:[:$]|CLP|USD|EUR|[ \t])*(" + NUMERO + r")(?![\d.,])[ \t]*\$?[ \t]*$"
    prefijos = {
        "neto": r"(?:monto |valor |total )?neto(?:\(\$\))?|sub[ \t]*total",
        "iva": r"(?:(?:\d+(?:[.,]\d+)?)[ \t]*%[ \t]*)?i\.?v\.?a\.?(?:[ \t]*\(?[ \t]*\d+(?:[.,]\d+)?[ \t]*%\)?)?",
        "total": r"(?<!sub)(?<!sub )(?<!sub  )(?:valor )?total(?: presupuesto)?",
    }
    datos = {}
    for campo, prefijo in prefijos.items():
        valores = re.findall(r"(?im)\b(?:" + prefijo + r")" + sufijo, texto)
        datos[campo] = monto(valores[-1], formato_ingles) if valores else None
    if datos["total"] is None and datos["neto"] is not None and datos["iva"] is not None:
        valor = _hallar(r"(?m) {12,}\$\s*(" + NUMERO + r")[ \t]*$\n[^\n]*\btotal[ \t]*$", texto)
        if valor and monto(valor, formato_ingles) == datos["neto"] + datos["iva"]:
            datos["total"] = monto(valor, formato_ingles)
    return datos


def _item(descripcion, cantidad, unitario, total, sku=None, unidad=None, ingles=False, **extra):
    peso = _hallar(r"\b(" + NUMERO + r")\s*(?:kilos?|kgs?)\b", descripcion)
    return dict(
        descripcion=" ".join(descripcion.split()), sku=sku, unidad=unidad or "un",
        cantidad=monto(cantidad, ingles), precio_unitario=monto(unitario, ingles),
        importe=monto(total, ingles), peso_presentacion_kg=monto(peso, ingles), **extra,
    )


def _filas_divisa(filas):
    patron = re.compile(r"^\d+\s+(.+?)\s+(USD|EUR)\s+(" + NUMERO + r")\s+(" + NUMERO
                        + r")\s+(" + NUMERO + r")\s+(" + NUMERO + r")\s+(" + NUMERO + r")$")
    items = []
    for fila, siguiente in zip(filas, filas[1:] + [""]):
        match = patron.match(fila.strip())
        if match:
            desc, divisa, cambio, precio, cant, unitario, importe = match.groups()
            resto = _hallar(r"\bkg[ \t]+(\d{1,3})[ \t]*$", siguiente)
            if resto and "." in unitario:
                unitario += resto
            variante = _hallar(r"(?i)\b(cosecha\s+\d{2,4})\b", siguiente)
            items.append(_item(
                f"{desc} {variante}" if variante else desc, cant, unitario, importe, unidad="kg",
                ingles=True, moneda_original=divisa, precio_original=monto(precio, True),
                tipo_cambio=monto(cambio, True),
            ))
    return items


def _filas_clp(filas, proveedor):
    patrones = {
        "MACC SpA": r"^([\w-]+) {2,}(.+?) {2,}(" + NUMERO + r") +\$ *(" + NUMERO
                    + r")(?: +\$ *(" + NUMERO + r"))? +\$ *(" + NUMERO + r")$",
        "Gourmet Select Ltda.": r"^\[([^\]]+)\] (.+?) {2,}(" + NUMERO + r")\s+Un\s+(" + NUMERO
                    + r")\s+(" + NUMERO + r")\s+IVA[^$]+\$ *(" + NUMERO + r")$",
        "Petainer Chile SpA": r"^(\d+) {2,}(.+?) {2,}(" + NUMERO + r") +\$ *(" + NUMERO
                    + r") *(\$) *(" + NUMERO + r")$",
        "Fodor SpA": r"^([\da-z]+) {2,}(.+?) {2,}(" + NUMERO + r") {2,}(" + NUMERO
                    + r")() {2,}(" + NUMERO + r")$",
        "Icylab SpA": r"^()(.+?) {2,}(" + NUMERO + r") +UN +\$ *(" + NUMERO
                    + r") +(SI|NO) +\$ *(" + NUMERO + r")$",
    }
    items = []
    for fila in filas:
        resultado = re.match(patrones[proveedor], fila.strip(), re.IGNORECASE)
        if resultado:
            sku, desc, cant, unitario, descuento, importe = resultado.groups()
            items.append(_item(
                desc, cant, unitario, importe, sku=sku or None,
                descuento=monto(descuento) if proveedor in ("MACC SpA", "Gourmet Select Ltda.") else None,
                descuento_tipo="%" if proveedor == "Gourmet Select Ltda." else None,
            ))
    return items


def _filas_slm(filas):
    patron = r"^\d+ {2,}(\S+) {2,}UN {2,}(\d+) {2,}(.+?) {2,}\$ *(" + NUMERO \
        + r") +\$ *(" + NUMERO + r") +\$ *(" + NUMERO + r")$"
    items = []
    for fila in filas:
        match = re.match(patron, fila.strip())
        if match:
            sku, cantidad, descripcion, descuento, precio, importe = match.groups()
            items.append(_item(descripcion, cantidad, precio, importe, sku=sku,
                               ingles=True, descuento=monto(descuento, True)))
    return items


def _filas_almacen(filas):
    patron = r"^\d+\s+(.+?) {2,}(" + NUMERO + r") {2,}(" + NUMERO + r") {2,}(" + NUMERO + r")$"
    items = []
    for fila, siguiente in zip(filas, filas[1:] + [""]):
        match = re.match(patron, fila.strip())
        if match:
            desc, cantidad, unitario, importe = match.groups()
            peso = _hallar(r" {2,}(" + NUMERO + r")\s*kg\s*$", siguiente)
            item = _item(desc, cantidad, unitario, importe)
            item["peso_presentacion_kg"] = monto(peso)
            items.append(item)
    return items


def _filas_distribuidoras(filas, proveedor):
    patron_nav = r"^(\d+)\s+(.+?) {2,}(" + NUMERO + r")\s*(KG|UN|LT|KGS)\s+" + NUMERO + r"\s+(USD|EUR|CLP|\$)?\s*(" + NUMERO + r")\s+(" + NUMERO + r")$"
    patron_gec = r"^\d+\s+(\S+)\s+(KGS?|UNS?|LT|UNI|CAJ|SAC)\s+(" + NUMERO + r")\s+(USD|EUR|CLP|\$)?\s*(" + NUMERO + r")\s+(?:" + NUMERO + r"\s+)?(" + NUMERO + r")$"
    items = []
    for fila, siguiente in zip(filas, filas[1:] + [""]):
        match = re.match(patron_nav if proveedor == "Navarro y Cía." else patron_gec, fila.strip(), re.I)
        if not match:
            continue
        if proveedor == "Navarro y Cía.":
            sku, desc, cant, unidad, divisa, precio, importe = match.groups()
        else:
            sku, unidad, cant, divisa, precio, importe = match.groups()
            desc = siguiente.strip() if re.match(r"^\s+[^\W\d]", siguiente) else sku
        extranjera = divisa in ("USD", "EUR")
        items.append(_item(
            desc, cant, None if extranjera else precio, importe, sku=sku,
            unidad="kg" if unidad.lower() == "kgs" else unidad.lower(),
            moneda_original=divisa if extranjera else None,
            precio_original=monto(precio) if extranjera else None,
        ))
    return items


def _filas_feyser(filas):
    patron = r"^(" + NUMERO + r")\s+\$\s*(" + NUMERO + r")\s+\$\s*(" + NUMERO + r")(?:\s|$)"
    items = []
    for fila in filas:
        match = re.match(patron, fila.strip())
        if match:
            cantidad, precio, importe = match.groups()
            items.append(_item("Etiquetas Zigurat 210 × 130 mm", cantidad, precio, importe, alternativa=True))
    return items


def leer_cotizacion(texto, remitente=None):
    """Devuelve datos verificables. Los campos que faltan quedan vacíos."""
    texto = texto.replace("COTIZACIÃ“N", "COTIZACIÓN").replace("SeÃ±or", "Señor").replace("\xa0", " ")
    if not re.search(r"\bcotizaci[oó]n(?:es)?\b|\bpre\s?forma\b|\bpresupuesto(?:\s+n[uú]mero)?\s*[:#]", texto[:5200], re.I):
        raise ValueError("El documento no se identifica como cotización o proforma.")
    proveedor = _proveedor(texto, remitente)
    rut = _receptor(texto, proveedor)
    folio, fecha = _identificar(texto, proveedor)
    vence, vigencia, vigencia_texto = _vencimiento(texto)
    filas = texto.splitlines()
    lectores = {
        "Bucarest SpA": _filas_divisa, "Almacén Cervecero SpA": _filas_almacen,
        "Impresora y Comercial Feyser Ltda.": _filas_feyser,
        "Comercial SLM Ltda.": _filas_slm,
        "Gecorp Ltda.": lambda lineas: _filas_distribuidoras(lineas, proveedor),
        "Navarro y Cía.": lambda lineas: _filas_distribuidoras(lineas, proveedor),
    }
    if proveedor in lectores:
        items = lectores[proveedor](filas)
    elif proveedor in ("MACC SpA", "Gourmet Select Ltda.", "Petainer Chile SpA", "Fodor SpA", "Icylab SpA"):
        items = _filas_clp(filas, proveedor)
    else:
        items = []
    totales = _totales(texto, proveedor in ("Bucarest SpA", "Comercial SLM Ltda."))
    divisa = _hallar(r"\bmoneda[ \t:]+(CLP|USD|EUR|UF)\b", texto[:2600])
    return dict(
        proveedor=proveedor, folio=folio, fecha_emision=fecha, rut_receptor=rut, moneda=divisa or "CLP",
        fecha_vencimiento=vence, vigencia_dias=vigencia, vigencia_texto=vigencia_texto, lineas=items, **totales,
    )


def leer_pdf(contenido):
    if len(contenido) > MAX_PDF or not contenido.startswith(b"%PDF-"):
        raise ValueError("Se requiere un PDF válido de hasta 20 MB.")
    try:
        documentos = PdfReader(BytesIO(contenido))
        if documentos.is_encrypted or len(documentos.pages) > 50:
            raise ValueError("El PDF está protegido o tiene más de 50 páginas.")
        texto = "\n".join(p.extract_text(extraction_mode="layout") for p in documentos.pages)
    except Exception as error:
        raise ValueError("No se pudo leer el texto del PDF.") from error
    return leer_cotizacion(texto)
