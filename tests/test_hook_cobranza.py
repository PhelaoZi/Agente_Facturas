# -*- coding: utf-8 -*-
"""El portero que manda la pregunta de cobranza al comando.

Existe porque el criterio correcto ya estaba escrito y no se usó igual. Lo que
estos tests cuidan son las dos mitades del equilibrio: que corte de verdad lo
que tiene que cortar, y que NO corte las consultas de detalle. Un portero que
molesta demasiado termina apagado, y un control apagado es peor que ninguno
porque uno se cree protegido.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "check_cobranza_con_comando.py"
BLOQUEADO = 2
PASA = 0


def correr(payload):
    return subprocess.run([sys.executable, str(HOOK)],
                          input=payload if isinstance(payload, str) else json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8")


def con_sql(sql):
    return correr({"tool_input": {"sql": sql}})


# ─── Lo que corta ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sql", [
    "SELECT SUM(monto_total) FROM ventas WHERE fecha_pago IS NULL",
    "select sum(coalesce(monto_total_ajustado, monto_total)) from ventas "
    "where tipo_documento != 61 and fecha_pago is null",
    # separado y en mayúsculas: el normalizador tiene que verlo igual
    "SELECT SUM (monto_total) FROM VENTAS WHERE fecha_pago   IS   NULL",
])
def test_corta_la_pregunta_de_cobranza(sql):
    r = con_sql(sql)
    assert r.returncode == BLOQUEADO
    assert "python -m scripts.por_cobrar" in r.stderr


def test_el_mensaje_explica_el_criterio_y_no_solo_prohibe():
    """Si solo dijera "no", el siguiente paso sería inventar otro SQL."""
    r = con_sql("SELECT SUM(monto_total) FROM ventas WHERE fecha_pago IS NULL")
    assert "30 dias" in r.stderr and "ritmo" in r.stderr


# ─── Lo que deja pasar ───────────────────────────────────────────────────────

@pytest.mark.parametrize("sql", [
    # detalle de pendientes: es lo que más se consulta, no puede molestar
    "SELECT folio, fecha, monto_total FROM ventas WHERE fecha_pago IS NULL",
    # totales que no son de cobranza
    "SELECT SUM(monto_total) FROM ventas WHERE fecha >= '2026-01-01'",
    # otra tabla
    "SELECT SUM(monto_cargo) FROM movimientos_banco WHERE fecha_pago IS NULL",
    "SELECT nombre, precio_neto_unitario FROM maestro_insumos",
])
def test_deja_pasar_lo_demas(sql):
    assert con_sql(sql).returncode == PASA


# ─── Nunca se cae ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("entrada", ["", "{", "null", '{"tool_input": null}', "{}"])
def test_una_entrada_rara_deja_pasar_en_vez_de_bloquear_todo(entrada):
    """Un portero que revienta bloquearía cualquier consulta a la base."""
    assert correr(entrada).returncode == PASA


# ─── Los dos frenos no se pueden separar ─────────────────────────────────────

CASOS = json.loads((Path(__file__).resolve().parent / "fixtures" /
                    "sql_cobranza.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sql", CASOS["bloquear"])
def test_corta_todos_los_casos_compartidos(sql):
    """La misma lista que lee la suite de Deno del chat de la nube. El criterio
    esta escrito dos veces —Python y TypeScript— porque corren en runtimes
    distintos; compartir los casos es lo unico que impide que se separen."""
    assert con_sql(sql).returncode == BLOQUEADO


@pytest.mark.parametrize("sql", CASOS["pasar"])
def test_deja_pasar_todos_los_casos_compartidos(sql):
    assert con_sql(sql).returncode == PASA
