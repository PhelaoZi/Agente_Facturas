r"""Previsualiza o carga PDFs y datos de cotizaciones extraídos de Gmail.

Ejemplos:
    python -m scripts.importar_cotizaciones "C:\ruta\cotizacion.pdf"
    python -m scripts.importar_cotizaciones --gmail "C:\ruta\fuentes.jsonl" --aplicar
"""

import argparse
import json
from collections import Counter
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.dashboard import get_conn
from app.negocio import cotizaciones, cotizaciones_parseo


def _desde_pdf(ruta):
    if ruta.stat().st_size > cotizaciones_parseo.MAX_PDF:
        raise ValueError("El PDF excede el límite de 20 MB.")
    contenido = ruta.read_bytes()
    return cotizaciones_parseo.leer_pdf(contenido), cotizaciones.fuente_pdf(ruta.name, contenido)


def _desde_gmail(documento):
    titulo = documento["titulo"]
    recibido = date.fromisoformat(documento["recibido"])
    if documento["tipo"] == "correo":
        if documento.get("receptor") is not True:
            raise ValueError("El correo no identifica explícitamente a Zigurat.")
        datos = dict(proveedor="MACC SpA", folio=documento["folio"], fecha_recepcion=recibido,
                     moneda="CLP", total=Decimal(documento["total"]))
        vence = cotizaciones_parseo.leer_fecha(documento.get("vencimiento"))
    elif documento["tipo"] == "adjunto":
        datos = cotizaciones_parseo.leer_cotizacion(documento["texto"], documento.get("remitente"))
        datos["fecha_recepcion"] = recibido
        vence = None
    else:
        raise ValueError("El tipo de fuente de Gmail no es válido.")
    fuente = cotizaciones.fuente_gmail(documento["id"], titulo, documento["tipo"] == "adjunto",
                                      fecha_recepcion=recibido, vencimiento_informado=vence)
    return datos, fuente


def _recolectar(rutas, gmail):
    validas, pendientes = [], []
    for ruta in rutas:
        try:
            validas.append(_desde_pdf(ruta))
        except (OSError, ValueError) as error:
            pendientes.append((ruta.name, str(error)))
    if gmail is not None:
        with gmail.open(encoding="utf-8-sig") as archivo:
            for fila, linea in enumerate(archivo, 1):
                titulo = f"Gmail, línea {fila}"
                try:
                    documento = json.loads(linea)
                    titulo = documento.get("titulo", titulo)
                    validas.append(_desde_gmail(documento))
                except (KeyError, ValueError, ArithmeticError) as error:
                    pendientes.append((titulo, str(error)))
    # Primero las versiones documentadas y al final los avisos que pueden vincularse.
    return sorted(validas, key=lambda entrada: entrada[1]["tipo"] == "correo"), pendientes


def _resumen(validas, rechazadas, nuevas=None, fuentes=None):
    print(f"Fuentes con datos verificables: {len(validas)}.")
    if nuevas is not None:
        print(f"Versiones nuevas: {nuevas}. Fuentes nuevas: {fuentes}.")
    print("Fuentes por proveedor:")
    for proveedor, cantidad in Counter(datos["proveedor"] for datos, _ in validas).most_common():
        print(f"  {proveedor}: {cantidad}")
    print(f"Documentos fuera de la carga: {len(rechazadas)}.")
    for titulo, motivo in rechazadas:
        print(f"  {titulo} — {motivo}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", nargs="*", type=Path)
    cli.add_argument("--gmail", type=Path, help="Fuentes extraídas de Gmail, en JSONL.")
    cli.add_argument("--aplicar", action="store_true", help="Guarda las fuentes verificadas en PostgreSQL.")
    args = cli.parse_args()
    if not args.pdf and not args.gmail:
        cli.error("Indica al menos un PDF o un archivo --gmail.")
    validas, rechazadas = _recolectar(args.pdf, args.gmail)
    if not args.aplicar or not validas:
        _resumen(validas, rechazadas)
        return
    with closing(get_conn()) as conn, conn, conn.cursor() as cur:
        resultados = [cotizaciones.registrar(cur, datos, fuente) for datos, fuente in validas]
    _resumen(validas, rechazadas, sum(r[1] for r in resultados), sum(r[2] for r in resultados))


if __name__ == "__main__":
    main()
