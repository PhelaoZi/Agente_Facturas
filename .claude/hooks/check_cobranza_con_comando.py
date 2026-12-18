#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_cobranza_con_comando.py — Zigurat ERP Hook

Corta el SQL al vuelo que pregunta "cuánto me deben" y manda al comando.

POR QUE EXISTE
--------------
El 2026-12-09 la pregunta "¿qué me queda por cobrar?" se respondió con un SQL
escrito en el momento: el criterio fue el ritmo de pago de cada cliente en vez
del plazo comercial de 30 días —quedaron fuera dos facturas por $325.983— y el
total se sumó a mano, $70.000 de más.

El criterio correcto ya estaba escrito en CLAUDE.md y en
`app/negocio/cobranza_semanal.py`, y aun así no se usó. Por eso esto es un hook
y no otro párrafo de documentación: una regla hay que acordarse de leerla, un
hook corta la llamada y no depende de la memoria de nadie.

QUE CORTA, EXACTAMENTE
----------------------
Solo la combinación que es casi siempre la pregunta de cobranza: una consulta
sobre `ventas` que filtra las no pagadas (`fecha_pago IS NULL`) **y además**
calcula un total (`SUM(`). Las consultas de detalle —ver las facturas de un
cliente, revisar una factura puntual— pasan sin ruido, que son las que más se
usan.

Si no puede entender la entrada, deja pasar: un portero que se cae y bloquea
todo es peor que el problema que vino a resolver.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

try:
    from app.negocio.cobranza_semanal import (COMANDO_POR_COBRAR,
                                              es_pregunta_de_cobranza)
except Exception:                      # sin el proyecto importable, deja pasar
    es_pregunta_de_cobranza = None     # (hay un test que lo cacharia al tiro)


def main():
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, EOFError, ValueError):
        sys.exit(0)
    if not isinstance(data, dict):        # 'null' es JSON valido y no tiene .get
        sys.exit(0)

    entrada = data.get("tool_input")
    sql = entrada.get("sql", "") if isinstance(entrada, dict) else ""
    if es_pregunta_de_cobranza is None:
        sys.exit(0)
    if es_pregunta_de_cobranza(sql):
        print(
            "BLOQUEADO: esto es la pregunta de cobranza y no se contesta con SQL.\n"
            f"Usa: {COMANDO_POR_COBRAR}\n"
            "\n"
            "Ese comando aplica el plazo comercial de 30 dias (no el ritmo de pago\n"
            "de cada cliente, que es otra cosa) y suma el total en codigo, sobre las\n"
            "mismas filas que imprime. Cita su salida tal cual.\n"
            "\n"
            "Si de verdad necesitas otro corte, pideselo a Christian explicando cual\n"
            "y por que el comando no sirve.",
            file=sys.stderr,
        )
        sys.exit(2)

    sys.exit(0)


if __name__ == "__main__":
    main()
