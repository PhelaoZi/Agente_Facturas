#!/usr/bin/env python3
"""Apoyo de la skill sii-compras: todo lo que se calcula SIN navegador.

La navegación del SII la hace el agente con Claude in Chrome; este script
resuelve lo determinista, para que no dependa de que el modelo lo calcule bien:

    python scripts/sii_compras.py plan [--desde AAAA-MM-DD] [--hasta AAAA-MM-DD]
        Rango pendiente (desde el día siguiente a la última compra cargada),
        cortado en semanas lunes-domingo, con las URLs de lista y descarga.
    python scripts/sii_compras.py mover [--minutos 60]
        Mueve los DTE_DOWN76308012*.xml recién bajados de Descargas a
        facturas-compras/, sin pisar archivos.
    python scripts/sii_compras.py revisar
        Lee los XML pendientes de facturas-compras/ SIN escribir en la BD:
        documentos por tipo, folios repetidos y proveedores sin clasificar.

Por qué semanas: el SII entrega como máximo 20 documentos por descarga XML.
Con más devuelve "Error al contribuyente" (visto el 2026-11-29).
Ruta completa del sitio en docs/sii/registro-compras.md.
"""
import argparse
import shutil
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _console import force_utf8  # noqa: E402

PORTAL = "https://www1.sii.cl/cgi-bin/Portal001"
TIPOS_A_DESCARGAR = (33, 34)          # factura y factura exenta; nunca la guía (52)
MAX_POR_DESCARGA = 20                 # límite del SII por archivo XML
DOCS_POR_PAGINA = 100                 # filas por página en la lista de recibidos
REPASO_DIAS = 7                       # días ya cargados que se vuelven a revisar
PREFIJO_DESCARGA = "DTE_DOWN76308012"  # así nombra el SII las descargas de Zigurat
DESCARGAS = Path.home() / "Downloads"
CARPETA_COMPRAS = Path(__file__).resolve().parent.parent / "facturas-compras"


# ─── Fechas y URLs (puras) ────────────────────────────────────────────────────

def desde_sugerido(ultima_cargada):
    """Repasa una semana ya cargada: una factura emitida antes de la última
    carga puede llegar al SII después. Recargar es inofensivo: los gastos son
    únicos por (folio, rut) y un precio solo cambia con una factura más nueva."""
    return ultima_cargada - timedelta(days=REPASO_DIAS)


def semanas(desde, hasta):
    """[(inicio, fin)] de lunes a domingo, recortadas al rango pedido."""
    tramos, inicio = [], desde
    while inicio <= hasta:
        domingo = inicio + timedelta(days=6 - inicio.weekday())
        fin = min(domingo, hasta)
        tramos.append((inicio, fin))
        inicio = fin + timedelta(days=1)
    return tramos


def _filtros(desde, hasta, tipo):
    return {"RUT_EMI": "", "FOLIO": "", "RZN_SOC": "", "FEC_DESDE": desde.isoformat(),
            "FEC_HASTA": hasta.isoformat(), "TPO_DOC": tipo, "ESTADO": "", "ORDEN": ""}


def url_lista(desde, hasta, tipo, pagina=1):
    """Lista de documentos recibidos (solo lectura)."""
    return f"{PORTAL}/mipeAdminDocsRcp.cgi?" + urlencode(
        {"NUM_PAG": pagina, "recaptcha-response": "", **_filtros(desde, hasta, tipo)})


def url_descarga(desde, hasta, tipo):
    """Botón "Archivo Respaldo": un XML con todo lo filtrado (máx. 20)."""
    return f"{PORTAL}/mipeDownLoad.cgi?" + urlencode(
        {"ORIGEN": "RCP", **_filtros(desde, hasta, tipo), "DOWNLOAD": "XML"})


# ─── Archivos ─────────────────────────────────────────────────────────────────

def _destino_libre(destino, nombre):
    """Ruta en `destino` que no pise nada: agrega "(sii N)" si hace falta."""
    ruta, n = destino / nombre, 2
    while ruta.exists():
        ruta = destino / f"{Path(nombre).stem} (sii {n}){Path(nombre).suffix}"
        n += 1
    return ruta


def mover_descargas(descargas, destino, minutos):
    """Mueve los XML del SII bajados en los últimos `minutos`. Devuelve las rutas nuevas."""
    corte = time.time() - minutos * 60
    recientes = sorted((f for f in descargas.glob(f"{PREFIJO_DESCARGA}*.xml")
                        if f.stat().st_mtime >= corte), key=lambda f: f.stat().st_mtime)
    movidos = []
    for archivo in recientes:
        ruta = _destino_libre(destino, archivo.name)
        shutil.move(str(archivo), str(ruta))
        movidos.append(ruta)
    return movidos


# ─── Revisión previa a la carga (pura) ────────────────────────────────────────

def proveedores_sin_clasificar(dtes, conocidos):
    """{rut: {nombre, documentos, total, items}} de proveedores que se saltarían."""
    nuevos = {}
    for d in dtes:
        if d["rut_emisor"] in conocidos:
            continue
        p = nuevos.setdefault(d["rut_emisor"], {"nombre": d["razon_social"], "documentos": 0,
                                                "total": 0, "items": []})
        p["documentos"] += 1
        p["total"] += d["monto_total"]
        p["items"] += [i["nombre"] for i in d["items"][:3] if i["nombre"] not in p["items"]]
    return nuevos


def folios_repetidos(dtes):
    """(rut, folio) que aparecen más de una vez entre las descargas."""
    cuenta = Counter((d["rut_emisor"], d["folio"]) for d in dtes)
    return [clave for clave, n in cuenta.items() if n > 1]


# ─── Comandos ─────────────────────────────────────────────────────────────────

def _ultima_compra_cargada():
    """Fecha de la compra más nueva en la BD (gastos o precio de insumo)."""
    import psycopg2
    import sync_compras
    with psycopg2.connect(**sync_compras.DB_CONFIG) as conn, conn.cursor() as cur:
        cur.execute("""SELECT GREATEST((SELECT max(fecha_emision) FROM gastos_operativos),
                                       (SELECT max(precio_fecha_dte) FROM maestro_insumos))""")
        return cur.fetchone()[0]


def cmd_plan(args):
    hasta = date.fromisoformat(args.hasta) if args.hasta else date.today()
    if args.desde:
        desde = date.fromisoformat(args.desde)
    else:
        ultima = _ultima_compra_cargada()
        desde = desde_sugerido(ultima)
        print(f"Última compra cargada: {ultima}  →  desde {desde} (repasa {REPASO_DIAS} días)")
    print(f"Rango: {desde} a {hasta}\n")
    print("1) Contar por semana en la lista (100 filas por página; si hay más, NUM_PAG=2...):")
    for tipo in TIPOS_A_DESCARGAR:
        print(f"   tipo {tipo}: {url_lista(desde, hasta, tipo)}")
    print(f"\n2) Descargar solo las semanas con documentos (máx. {MAX_POR_DESCARGA} cada una):")
    for inicio, fin in semanas(desde, hasta):
        for tipo in TIPOS_A_DESCARGAR:
            print(f"   {inicio} {fin} {tipo} {url_descarga(inicio, fin, tipo)}")


def cmd_mover(args):
    movidos = mover_descargas(DESCARGAS, CARPETA_COMPRAS, args.minutos)
    print(f"Movidos a {CARPETA_COMPRAS.name}/: {len(movidos)}")
    for ruta in movidos:
        print(f"  {ruta.name}")


def _pendientes():
    import sync_compras
    procesados = sync_compras._load_procesados()
    return [f for f in sorted(CARPETA_COMPRAS.glob("*.xml")) if f.name not in procesados]


def cmd_revisar(args):
    import sync_compras
    archivos = _pendientes()
    dtes = [d for f in archivos for d in sync_compras.parse_contenido(f.read_bytes(), f.name)]
    print(f"Archivos pendientes: {len(archivos)} | documentos: {len(dtes)} | "
          f"por tipo: {dict(Counter(d['tipo_dte'] for d in dtes))}")
    if dtes:
        print(f"Fechas: {min(d['fecha'] for d in dtes)} a {max(d['fecha'] for d in dtes)}")
    for rut, folio in folios_repetidos(dtes):
        print(f"  ⚠ Folio {folio} de {rut} viene en más de una descarga")
    conocidos = set(sync_compras.PROVEEDORES_INSUMOS) | set(sync_compras.PROVEEDORES_GASTOS)
    nuevos = proveedores_sin_clasificar(dtes, conocidos)
    print(f"Proveedores sin clasificar: {len(nuevos)}")
    for rut, p in sorted(nuevos.items(), key=lambda x: -x[1]["total"]):
        print(f"  {rut}  {p['nombre'][:40]}  {p['documentos']} docs  ${p['total']:,}")
        print(f"      ítems: {'; '.join(p['items'])[:160]}")


def main(argv=None):
    force_utf8()
    parser = argparse.ArgumentParser(description="Apoyo para bajar compras del SII")
    sub = parser.add_subparsers(dest="comando", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--desde")
    plan.add_argument("--hasta")
    mover = sub.add_parser("mover")
    mover.add_argument("--minutos", type=int, default=60)
    sub.add_parser("revisar")
    args = parser.parse_args(argv)
    {"plan": cmd_plan, "mover": cmd_mover, "revisar": cmd_revisar}[args.comando](args)


if __name__ == "__main__":
    main()
