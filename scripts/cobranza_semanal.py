#!/usr/bin/env python3
"""
cobranza_semanal.py - Zigurat ERP

El lunes de cobranza en un comando:

    python -m scripts.cobranza_semanal

1. Carga a la base los XML que estén en `facturas-ventas/` y todavía no estén.
2. Genera el PDF de cada factura vencida, desde su XML (nunca del SII).
3. Arma la página de cobranza con los datos del día.
4. Informa qué quedó sin poder hacer y qué falta bajar del SII.

POR QUE ES UN COMANDO Y NO UNA TAREA QUE CORRE SOLA
---------------------------------------------------
El paso que falta —bajar los XML nuevos del SII— necesita la sesión de
Christian abierta en el navegador, y el cortafuegos del SII corta el patrón
automatizado (2026-12-01: de 8 PDF bajó uno y rechazó el resto). Automatizar
eso sin supervisión prometería algo que un domingo cualquiera no va a
funcionar. Todo lo demás sí corre solo, y este comando dice exactamente qué
falta para que nada quede a medias en silencio.

El informe nunca finge éxito: lo que no se pudo hacer sale listado con su
motivo y el comando termina en 1.
"""
import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from xml.etree.ElementTree import ParseError

from pypdf.errors import PdfReadError

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.negocio import dte_impreso  # noqa: E402
from app.negocio.cobranza_semanal import armar  # noqa: E402
from scripts.generar_pdf_dte import generar  # noqa: E402

ENTRADA = RAIZ / "facturas-ventas"
SALIDA = Path.home() / "OneDrive" / "Escritorio"
PATRON_FOLIO = re.compile(r"<TipoDTE>(\d+)</TipoDTE>\s*<Folio>(\d+)</Folio>")


def _linea(titulo):
    print(f"\n{titulo}\n{'-' * len(titulo)}")


def folios_en_disco():
    """Qué (tipo, folio) hay en los XML de `facturas-ventas/`, por archivo."""
    por_archivo = {}
    for ruta in sorted(ENTRADA.glob("*.xml")):
        texto = ruta.read_text(encoding=dte_impreso.ENCODING_SII, errors="replace")
        claves = {(int(t), int(f)) for t, f in PATRON_FOLIO.findall(texto)}
        if claves:
            por_archivo[ruta] = claves
    return por_archivo


def folios_en_base(cur):
    cur.execute("SELECT tipo_documento, folio FROM ventas")
    return {(f["tipo_documento"], f["folio"]) for f in cur.fetchall()}


def importar_lo_nuevo(cur):
    """Importa solo los XML que traen algún documento que la base no tiene."""
    from app.dashboard import importar_dte
    cargados = folios_en_base(cur)
    nuevos = [ruta for ruta, claves in folios_en_disco().items()
              if claves - cargados]
    if not nuevos:
        print("  Nada nuevo: todos los XML de facturas-ventas/ ya están cargados.")
        return []
    print(f"  {len(nuevos)} archivo(s) con documentos nuevos.")
    resultados = importar_dte([(r.name, r.read_bytes()) for r in nuevos])
    for res in resultados.get("resultados", []):
        estado = res.get("estado", "?")
        print(f"  [{estado.upper():<7}] {res['nombre']}"
              + (f"  {'; '.join(res['errores'])}" if res.get("errores") else ""))
    return resultados.get("resultados", [])


def _publicar_pdf(folio, destino, cliente):
    """Mueve a la entrega solo el PDF que pasó la verificación."""
    with TemporaryDirectory(dir=destino) as temporal:
        ruta, _ = generar(folio, Path(temporal), cliente)
        return ruta.rename(destino / ruta.name)


def generar_pdfs(destino, cobro):
    """Un PDF por factura vencida. Devuelve (hechos, fallidos)."""
    hechos, fallidos = [], []
    for cliente in cobro:
        for factura in cliente["facturas"]:
            folio = factura["folio"]
            try:
                ruta = _publicar_pdf(folio, destino, cliente["nombre"])
                hechos.append(ruta)
                print(f"  [OK]    {ruta.name}")
            except (ValueError, OSError, ParseError, PdfReadError) as error:
                fallidos.append((folio, str(error)))
                print(f"  [FALTA] folio {folio}: {error}")
    return hechos, fallidos


def escribir_pagina(datos, destino):
    """Escribe el mismo corte usado para generar los PDF."""
    plantilla = (RAIZ / "app" / "cobranza_pagina.html").read_text(encoding="utf-8")
    marca = "/*__DATOS__*/{}"
    if marca not in plantilla:
        raise ValueError("La plantilla perdió la marca donde se inyectan los datos.")
    html = plantilla.replace(marca, json.dumps(datos, ensure_ascii=False))
    ruta = destino / "cobranza.html"
    ruta.write_text(html, encoding="utf-8")
    return ruta


def preparar_entrega(destino, datos):
    """Cada corrida deja su propia entrega dentro de la carpeta semanal."""
    destino.mkdir(parents=True, exist_ok=True)
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    entrega = Path(mkdtemp(prefix=f"Entrega-{marca}-", dir=destino))
    hechos, fallidos = generar_pdfs(entrega, datos["cobro"])
    pagina = {
        **datos, "carpeta_pdf": str(entrega),
        "pdf_faltantes": [folio for folio, _ in fallidos],
    }
    return escribir_pagina(pagina, entrega), hechos, fallidos


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--salida", default=None, help="carpeta de la semana")
    p.add_argument("--sin-importar", action="store_true",
                   help="no cargar XML nuevos, solo PDF y página")
    args = p.parse_args()

    from app.dashboard import get_conn
    hoy = date.today()
    lunes = hoy.fromordinal(hoy.toordinal() - hoy.weekday())
    destino = Path(args.salida) if args.salida else SALIDA / f"Cobranza {lunes}"

    print("=" * 66)
    print(f"COBRANZA DE LA SEMANA · lunes {lunes} · generado el {hoy}")
    print("=" * 66)

    if not args.sin_importar:
        _linea("1. XML nuevos a la base")
        with get_conn() as conn, conn.cursor() as cur:
            importar_lo_nuevo(cur)

    with get_conn() as conn, conn.cursor() as cur:
        datos = armar(cur, hoy=hoy)

    _linea("2. Entrega de cobranza")
    ruta_html, hechos, fallidos = preparar_entrega(destino, datos)
    print(f"  {ruta_html}")
    print(f"  {datos['cobro_facturas']} factura(s) por cobrar · "
          f"${datos['cobro_total']:,} · {len(datos['cobro'])} cliente(s)")

    _linea("Resumen")
    print(f"  Carpeta de esta entrega ({len(hechos)} PDF): {ruta_html.parent}")
    print(f"  Cartera total: ${datos['cartera_total']:,} en "
          f"{datos['cartera_facturas']} facturas")
    if fallidos:
        print(f"\n  FALTAN {len(fallidos)} PDF:")
        for folio, motivo in fallidos:
            print(f"    folio {folio}: {motivo}")
    print("\n  Para verlo en el teléfono, pídele a Claude que publique la página.")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
