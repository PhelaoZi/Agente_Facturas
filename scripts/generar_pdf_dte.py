#!/usr/bin/env python3
"""
generar_pdf_dte.py - Zigurat ERP

Prioriza el PDF original del SII archivado para el folio. Si aún no está
archivado, arma la copia desde el XML original.

POR QUE
-------
El portal del SII sirve el PDF, pero depende de la sesion abierta y su
cortafuegos corta las descargas automatizadas: el 2026-12-01, de 8 facturas
bajo una y rechazo el resto ("Request Rejected"). Los XML ya estan en disco y
traen el timbre electronico, asi que el documento se puede armar aca y el lunes
deja de depender de un sitio externo.

El timbre NO se recalcula: se copia del XML tal cual. Ver `app/negocio/dte_impreso`.

USO
---
    python -m scripts.generar_pdf_dte 4776 4784          # folios puntuales
    python -m scripts.generar_pdf_dte --vencidas         # las que pasaron el plazo
    python -m scripts.generar_pdf_dte --vencidas --salida "C:/.../Cobranza"
    python -m scripts.generar_pdf_dte --vencidas --simular   # solo listar
"""
import argparse
import re
import sys
import unicodedata
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from shutil import copyfile

from pypdf.errors import PdfReadError

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.negocio import dte_impreso  # noqa: E402

CARPETAS_XML = ["facturas-ventas", "dte-archivo", "Notas de Credito"]
ARCHIVO_PDF_SII = RAIZ / "dte-archivo" / "PDF-SII"
PLAZO_COBRO = 30
PATRON_RUT_PDF = re.compile(r"R\.U\.T\.:\s*([\d.]+\s*-\s*[\dK])")
PATRON_TOTAL_PDF = re.compile(r"\bTOTAL\s*\$\s*([\d.]+)")


def _sin_tildes(texto):
    """Nombres de archivo que no dependan del encoding de quien los abra."""
    plano = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in plano if not unicodedata.combining(c))


def nombre_archivo(datos, cliente=None):
    corto = (cliente or datos["receptor"]["razon"]).title()
    for ruido in (" Limitada", " Spa", " S.A.", " Ltda", " E.I.R.L.", " Spa."):
        corto = corto.replace(ruido, "")
    limpio = "".join(c for c in _sin_tildes(corto) if c.isalnum() or c in " -")
    # Sacar "&" o "." deja huecos dobles ("A & C" -> "A  C"): se colapsan.
    return f"Factura {datos['folio']} - {' '.join(limpio.split())[:40]}.pdf"


def buscar_xml(folio, tipo=33, carpetas=None):
    """Primer <Documento> de ese folio entre los XML del proyecto."""
    for carpeta in (carpetas or CARPETAS_XML):
        for ruta in sorted((RAIZ / carpeta).glob("*.xml")):
            texto = ruta.read_text(encoding=dte_impreso.ENCODING_SII, errors="replace")
            doc = dte_impreso.extraer_documento(texto, folio, tipo)
            if doc:
                return doc, ruta
    return None, None


def buscar_pdf_original(datos):
    """Busca el original por folio y mes de emisión, sin adivinar el cliente."""
    if datos["tipo"] != 33:
        return None
    fecha = date.fromisoformat(datos["fecha"])
    carpeta = ARCHIVO_PDF_SII / f"{fecha.year:04}" / f"{fecha.month:02}"
    candidatos = list(carpeta.glob(f"Factura {int(datos['folio'])} - *.pdf"))
    if len(candidatos) > 1:
        raise ValueError(f"Hay más de un PDF original archivado para el folio {datos['folio']}.")
    return candidatos[0] if candidatos else None


def verificar_pdf_original(ruta, datos):
    """Valida la identidad y el total del PDF archivado en ambas copias."""
    from pypdf import PdfReader

    patron_folio = re.compile(rf"FACTURA ELECTRONICA\s+N[º°]\s*{int(datos['folio'])}\b")
    ruts_esperados = {datos[parte]["rut"].upper().replace(".", "")
                      for parte in ("emisor", "receptor")}
    fecha_esperada = dte_impreso.fecha_larga(datos["fecha"]).upper()
    paginas = PdfReader(ruta).pages
    if len(paginas) != 2:
        raise ValueError(f"El PDF original del folio {datos['folio']} no tiene dos páginas.")
    for numero, pagina in enumerate(paginas, 1):
        texto = " ".join((pagina.extract_text() or "").upper().split())
        ruts = {re.sub(r"[.\s]", "", rut) for rut in PATRON_RUT_PDF.findall(texto)}
        total = PATRON_TOTAL_PDF.search(texto)
        if (not patron_folio.search(texto) or fecha_esperada not in texto
                or not ruts_esperados <= ruts or not total
                or Decimal(total[1].replace(".", "")) != Decimal(datos["total"])):
            raise ValueError(f"El PDF original del folio {datos['folio']} no cuadra "
                             f"con su XML en la página {numero}.")


def folios_vencidos(hoy=None):
    """Facturas sin pagar que ya pasaron el plazo, de clientes cobrables."""
    from app.dashboard import get_conn
    hoy = hoy or date.today()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT v.folio, c.razon_social,
                   COALESCE(v.monto_total_ajustado, v.monto_total)::bigint AS total
            FROM ventas v JOIN clientes c ON c.rut_cliente = v.rut_cliente
            WHERE v.tipo_documento = 33 AND v.fecha_pago IS NULL
              AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
              AND COALESCE(c.estado, '') <> 'incobrable'
              AND v.fecha < %s
            ORDER BY v.fecha
        """, (hoy - timedelta(days=PLAZO_COBRO),))
        return [dict(f) for f in cur.fetchall()]


def generar(folio, destino, cliente=None, tipo=33):
    """Copia el original verificado o genera desde XML si no está archivado."""
    doc, origen = buscar_xml(folio, tipo)
    if not doc:
        raise ValueError(f"No encontré el XML del folio {folio} en {', '.join(CARPETAS_XML)}.")
    datos = dte_impreso.parsear(doc)
    if not datos["ted"]:
        raise ValueError(f"El XML del folio {folio} no trae timbre electrónico.")
    ruta = Path(destino) / nombre_archivo(datos, cliente)
    original = buscar_pdf_original(datos)
    if original:
        try:
            verificar_pdf_original(original, datos)
        except PdfReadError as error:
            raise ValueError(f"No pude leer el PDF original del folio {folio}: {error}") from error
        copyfile(original, ruta)
        return ruta, original
    dte_impreso.escribir_pdf(datos, ruta)
    problemas = dte_impreso.verificar_pdf(datos, ruta)
    if problemas:
        ruta.unlink(missing_ok=True)
        raise ValueError(f"El PDF del folio {folio} no cuadra con su XML: "
                         + "; ".join(problemas))
    return ruta, origen


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folios", nargs="*", type=int, help="folios a generar")
    p.add_argument("--vencidas", action="store_true",
                   help=f"todas las pendientes con más de {PLAZO_COBRO} días")
    p.add_argument("--salida", default=None, help="carpeta destino")
    p.add_argument("--simular", action="store_true", help="solo listar, sin escribir")
    args = p.parse_args()

    if args.vencidas:
        pendientes = folios_vencidos()
        objetivo = [(f["folio"], f["razon_social"]) for f in pendientes]
    else:
        objetivo = [(f, None) for f in args.folios]
    if not objetivo:
        p.error("indica folios o usa --vencidas")

    destino = Path(args.salida or (RAIZ / "cobranza" / date.today().isoformat()))
    print(f"{len(objetivo)} documento(s) · destino {destino}\n")
    if args.simular:
        for folio, cliente in objetivo:
            doc, origen = buscar_xml(folio)
            original = buscar_pdf_original(dte_impreso.parsear(doc)) if doc else None
            fuente = f"XML en {origen.name}" if origen else "SIN XML LOCAL"
            if original:
                fuente = f"PDF SII en {original.name}"
            print(f"  {folio}  {cliente or ''}  {fuente}")
        return 0

    destino.mkdir(parents=True, exist_ok=True)
    fallidos = []
    for folio, cliente in objetivo:
        try:
            ruta, origen = generar(folio, destino, cliente)
            print(f"  [OK]    {ruta.name}  ({ruta.stat().st_size:,} bytes, de {origen.name})")
        except (ValueError, OSError) as error:
            fallidos.append(folio)
            print(f"  [FALLA] folio {folio}: {error}")
    print(f"\n{len(objetivo) - len(fallidos)} de {len(objetivo)} generados.")
    if fallidos:
        print(f"Sin PDF: {', '.join(str(f) for f in fallidos)}. "
              f"Esos XML hay que bajarlos del SII (skill sii-ventas).")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
