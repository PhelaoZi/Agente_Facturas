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
import re
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.negocio import dte_impreso  # noqa: E402
from app.negocio.cobranza_semanal import PLAZO_COBRO  # noqa: E402
from scripts.generar_pdf_dte import generar, folios_vencidos  # noqa: E402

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


def generar_pdfs(destino):
    """Un PDF por factura vencida. Devuelve (hechos, fallidos)."""
    pendientes = folios_vencidos()
    if not pendientes:
        print(f"  Ninguna factura pasó los {PLAZO_COBRO} días: no hay nada que cobrar.")
        return [], []
    destino.mkdir(parents=True, exist_ok=True)
    hechos, fallidos = [], []
    for f in pendientes:
        try:
            ruta, _ = generar(f["folio"], destino, f["razon_social"])
            hechos.append(ruta)
            print(f"  [OK]    {ruta.name}")
        except (ValueError, OSError) as error:
            fallidos.append((f["folio"], str(error)))
            print(f"  [FALTA] folio {f['folio']}: {error}")
    return hechos, fallidos


def escribir_pagina(cur, destino, carpeta_pdf):
    """Arma el HTML de la página con los datos de hoy."""
    import json
    from app.negocio import cobranza_semanal as datos_mod
    datos = datos_mod.armar(cur, carpeta_pdf=carpeta_pdf)
    plantilla = (RAIZ / "app" / "cobranza_pagina.html").read_text(encoding="utf-8")
    marca = "/*__DATOS__*/{}"
    if marca not in plantilla:
        raise ValueError("La plantilla perdió la marca donde se inyectan los datos.")
    html = plantilla.replace(marca, json.dumps(datos, ensure_ascii=False))
    ruta = destino / "cobranza.html"
    ruta.write_text(html, encoding="utf-8")
    return ruta, datos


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

    _linea("2. PDF de las facturas vencidas")
    hechos, fallidos = generar_pdfs(destino)

    _linea("3. Página de cobranza")
    with get_conn() as conn, conn.cursor() as cur:
        ruta_html, datos = escribir_pagina(cur, destino, str(destino))
    print(f"  {ruta_html}")
    print(f"  {datos['cobro_facturas']} factura(s) por cobrar · "
          f"${datos['cobro_total']:,} · {len(datos['cobro'])} cliente(s)")

    _linea("Resumen")
    print(f"  PDF listos en: {destino}")
    print(f"  Cartera total: ${datos['cartera_total']:,} en "
          f"{datos['cartera_facturas']} facturas")
    if fallidos:
        print(f"\n  FALTAN {len(fallidos)} PDF porque no está su XML:")
        for folio, _ in fallidos:
            print(f"    folio {folio}")
        print("    Bájalos del SII (skill sii-ventas), déjalos en facturas-ventas/")
        print("    y vuelve a correr este comando.")
    print("\n  Para verlo en el teléfono, pídele a Claude que publique la página.")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
