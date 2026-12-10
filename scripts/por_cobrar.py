#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Qué facturas se pueden cobrar hoy. Una sola respuesta, con su total.

    python -m scripts.por_cobrar

POR QUE EXISTE
--------------
El 2026-12-09 Christian preguntó qué le quedaba por cobrar y la respuesta salió
de un SQL escrito al vuelo, con un criterio inventado —el ritmo de pago de cada
cliente en vez del plazo comercial— y con el total sumado a mano. Faltaron dos
facturas por $325.983 y el total venía $70.000 arriba.

Las dos fallas tienen el mismo arreglo: **que la cifra no la produzca nadie que
pueda equivocarse**. Este comando lee la misma capa que arma la página de
cobranza del lunes (`app/negocio/cobranza_semanal.armar`), así que la respuesta
del chat y la del lunes no pueden decir cosas distintas, y el total lo suma el
código a partir de las mismas filas que imprime. Hay un test que lo exige.

QUE ES "POR COBRAR"
-------------------
Factura de venta (tipo 33), sin `fecha_pago`, con saldo mayor que cero, de un
cliente que no está marcado incobrable, y que ya pasó los **30 días de plazo
comercial**. El ritmo de pago de cada cliente NO entra acá: sirve para ordenar
la cartera y para proyectar la caja, no para decidir qué se reclama.
"""
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from _console import force_utf8          # ejecutado como script
except ImportError:
    from scripts._console import force_utf8  # importado como paquete (tests)

force_utf8()

from app.negocio import cobranza_semanal  # noqa: E402

ANCHO = 72


def pesos(n):
    return "$" + f"{int(n):,}".replace(",", ".")


def render(datos):
    """Las líneas del informe. Recibe lo que devuelve `armar`, no toca la base."""
    out = [
        "=" * ANCHO,
        f"POR COBRAR AL {date.fromisoformat(datos['hoy']).strftime('%d-%m-%Y')}"
        f"  ·  plazo comercial {datos['plazo']} días",
        "=" * ANCHO,
    ]
    if not datos["cobro"]:
        out.append("  No hay facturas vencidas. Nada que cobrar hoy.")
    for c in datos["cobro"]:
        out.append(f"  {c['nombre'][:48]:<48} {pesos(c['total']):>12}")
        for f in c["facturas"]:
            out.append(f"      {f['folio']}   emitida {f['fecha']}   "
                       f"{pesos(f['monto']):>10}   {f['atraso']} días vencida")
    out += [
        "-" * ANCHO,
        f"  TOTAL POR COBRAR: {datos['cobro_facturas']} factura(s) de "
        f"{len(datos['cobro'])} cliente(s)"
        f"{pesos(datos['cobro_total']):>{ANCHO - 46}}",
        "=" * ANCHO,
    ]

    dentro_n = datos["cartera_facturas"] - datos["cobro_facturas"]
    dentro_m = datos["cartera_total"] - datos["cobro_total"]
    out.append(f"  Fuera de esta lista: {dentro_n} factura(s) todavía dentro del "
               f"plazo ({pesos(dentro_m)})")
    if datos["incobrable_facturas"]:
        out.append(f"                       {datos['incobrable_facturas']} de "
                   f"clientes incobrables ({pesos(datos['incobrable_total'])})")
    return out


def main():
    from app.dashboard import get_conn
    with closing(get_conn()) as conn, conn.cursor() as cur:
        datos = cobranza_semanal.armar(cur)
    print("\n".join(render(datos)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
