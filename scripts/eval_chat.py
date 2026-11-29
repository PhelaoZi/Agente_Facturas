#!/usr/bin/env python3
"""Set de evaluación del chat de negocio: aciertos y costo por modelo.

Corre preguntas de negocio con respuesta conocida contra el agente del chat
(el mismo `orchestrator.run` que usa el dashboard) y compara la respuesta con
la cifra que da la base con las queries canónicas. **Gasta tokens de
OpenRouter**: por eso no es parte de la suite de pytest y se corre a mano.

Para qué sirve: decidir con datos qué modelo usar en el chat. Cambiar de modelo
"porque salió uno nuevo" es apostar; con esto se ve cuánto acierta y cuánto
cuesta cada uno sobre las preguntas de verdad del negocio.

Las cifras esperadas se calculan en vivo desde la BD (no van escritas aquí),
así el eval sigue siendo válido aunque lleguen facturas nuevas.

Uso:
    python scripts/eval_chat.py                          # modelo default del chat
    python scripts/eval_chat.py --modelos z-ai/glm-5.2 anthropic/claude-sonnet-5
    python scripts/eval_chat.py --solo 1                 # una sola pregunta (prueba)
"""
import argparse
import re
import sys
import unicodedata
import uuid
from datetime import date
from pathlib import Path

from _console import force_utf8

force_utf8()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Tolerancia para montos escritos en millones ("113,0 millones" vs $113.013.363).
TOLERANCIA_MILLONES = 0.01
# Montos menores a esto no se buscan en "millones" (un 4,3 suelto no es plata).
MINIMO_PARA_MILLONES = 1_000_000

RE_NUMERO = re.compile(r"\d{1,3}(?:[.,]\d{3})+|\d+")
RE_TIPO_SOCIEDAD = re.compile(r"\s+(limitada|ltda\.?|spa|s\.a\.?|e\.?i\.?r\.?l\.?)$")
RE_MILLONES = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:millones|mill\.?|MM)\b", re.IGNORECASE)


# ─── Corrector (funciones puras, testeadas en tests/test_eval_chat.py) ────────

def _sin_tildes(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto)
                   if unicodedata.category(c) != "Mn").lower()


def _numeros_enteros(texto):
    """Todos los números del texto, tomando '.' y ',' como separador de miles."""
    return [int(re.sub(r"[.,]", "", n)) for n in RE_NUMERO.findall(texto)]


def contiene_monto(texto, esperado):
    """¿El texto trae el monto exacto, o el mismo monto escrito en millones?"""
    esperado = round(esperado)
    if esperado in _numeros_enteros(texto):
        return True
    if abs(esperado) < MINIMO_PARA_MILLONES:
        return False
    for m in RE_MILLONES.findall(texto):
        valor = float(m.replace(",", ".")) * 1_000_000
        if abs(valor - esperado) <= abs(esperado) * TOLERANCIA_MILLONES:
            return True
    return False


def contiene_entero(texto, esperado):
    return esperado in _numeros_enteros(texto)


def contiene_texto(texto, esperado):
    """Nombre contenido en el texto, sin exigir el tipo de sociedad al final."""
    nombre = RE_TIPO_SOCIEDAD.sub("", _sin_tildes(esperado)).strip()
    return nombre in _sin_tildes(texto)


# ─── Preguntas: (pregunta, función que da lo esperado, corrector) ─────────────

def _esperado_total_historico(cur):
    from app.negocio import ventas
    return ventas.total(cur)["total"]


def _esperado_deuda_total(cur):
    from app.briefing import data
    return data.resumen_cobranza(cur)["total"]


def _esperado_mejor_cliente(cur):
    from app.negocio import ventas
    return ventas.ranking(cur, limite=1)[0]["cliente"]


def _esperado_cream_ale_anio(cur):
    cur.execute("""
        SELECT COALESCE(SUM(ingreso_neto_atribuido), 0) AS total
        FROM v_ingreso_producto
        WHERE cerveza = 'Cream Ale' AND fecha_evento >= %s
    """, (date(date.today().year, 1, 1),))
    return float(cur.fetchone()["total"])


def _esperado_facturas_vdt(cur):
    from app.briefing import data
    return data.deuda_cliente(cur, "VDT SPA")["n_facturas"]


PREGUNTAS = [
    ("¿Cuánto hemos vendido en total, en todo el histórico?",
     _esperado_total_historico, contiene_monto),
    ("¿Cuánto es la deuda total pendiente de cobro hoy?",
     _esperado_deuda_total, contiene_monto),
    ("¿Cuál es el cliente que más nos ha comprado en toda la historia?",
     _esperado_mejor_cliente, contiene_texto),
    (f"¿Cuánta plata neta dejó la Cream Ale en {date.today().year}?",
     _esperado_cream_ale_anio, contiene_monto),
    ("¿Cuántas facturas tiene pendientes de pago VDT SPA?",
     _esperado_facturas_vdt, contiene_entero),
]


# ─── Ejecución (gasta tokens) ─────────────────────────────────────────────────

SQL_COSTO_SESION = """
    SELECT COALESCE(SUM(costo_usd), 0) AS costo, COUNT(*) AS vueltas
    FROM chat_telemetria WHERE session_id = %s
"""


def _preguntar(pregunta, modelo):
    """Una pregunta en una sesión nueva, para que no arrastre contexto."""
    from app.agent import orchestrator
    from app.canvas.artifacts import Collector
    collector = Collector()
    session_id = f"eval-{uuid.uuid4()}"
    texto, _ = orchestrator.run(pregunta, collector, session_id, model=modelo)
    # Lo publicado en el lienzo también es respuesta: el modelo puede poner la
    # cifra en un KPI y no repetirla en el texto.
    lienzo = " ".join(str(a.payload) for a in collector.items)
    return f"{texto}\n{lienzo}", session_id


def _evaluar_modelo(cur, modelo, preguntas):
    """Corre las preguntas con un modelo. Devuelve (aciertos, costo_usd)."""
    aciertos, costo = 0, 0.0
    for pregunta, esperado_fn, corrector in preguntas:
        esperado = esperado_fn(cur)
        try:
            respuesta, session_id = _preguntar(pregunta, modelo)
        except Exception as e:
            print(f"  ✗ ERROR  {pregunta}\n           {e}")
            continue
        ok = corrector(respuesta, esperado)
        aciertos += ok
        cur.execute(SQL_COSTO_SESION, (session_id,))
        fila = cur.fetchone()
        costo += float(fila["costo"])
        print(f"  {'✓' if ok else '✗'} {pregunta}  (esperado: {esperado}, "
              f"{fila['vueltas']} vueltas, US${float(fila['costo']):.4f})")
        if not ok:
            print(f"           respuesta: {respuesta[:200]!r}")
    return aciertos, costo


def main(argv=None):
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from app.config import DB_URL
    from app.agent.orchestrator import run as _run

    parser = argparse.ArgumentParser(description="Evalúa el chat por modelo")
    default = _run.__defaults__[-1]
    parser.add_argument("--modelos", nargs="+", default=[default])
    parser.add_argument("--solo", type=int, help="correr solo las primeras N preguntas")
    args = parser.parse_args(argv)
    preguntas = PREGUNTAS[:args.solo] if args.solo else PREGUNTAS

    conn = psycopg2.connect(DB_URL, cursor_factory=RealDictCursor)
    conn.autocommit = True      # solo lee; así cada SELECT ve la telemetría recién escrita
    resumen = []
    try:
        with conn.cursor() as cur:
            for modelo in args.modelos:
                print(f"\n=== {modelo} ===")
                aciertos, costo = _evaluar_modelo(cur, modelo, preguntas)
                resumen.append((modelo, aciertos, costo))
    finally:
        conn.close()

    print("\n=== Resumen ===")
    for modelo, aciertos, costo in resumen:
        print(f"  {modelo:40s} {aciertos}/{len(preguntas)} aciertos   US${costo:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
