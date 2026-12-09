# tests/test_dashboard_cobranza.py
"""El panel de Cobranza solo muestra lo que de verdad se puede cobrar.

Una factura anulada por nota de crédito queda en cero y su `fecha_pago` sigue
en NULL — correctamente, porque nunca se pagó: se anuló. Pero NO es cobrable, y
hasta el 2026-12-07 el panel no la filtraba. El daño medido ese día contra la
base real:

- "Por cobrar" decía **48 facturas** cuando eran 33.
- "Vencido +30d" decía **23 facturas** cuando eran 8.
- Aparecían clientes que no deben nada (Comercial Baco, Primos, Caur Bar), con
  todas sus facturas en cero.
- Lo peor: `MAX(CURRENT_DATE - fecha)` agarraba la anulada y envejecía al
  cliente. **VDT salía con 489 días de atraso cuando su factura más vieja con
  saldo lleva 40.** Inversiones y A&C salían con 350 cuando llevan 33.

Los montos nunca estuvieron mal (una factura en cero suma cero), por eso el bug
sobrevivió: el total cuadraba y los conteos no.

Además, un cliente castigado como incobrable no va en "Cobrar hoy": castigar es
justamente dejar de cobrarle. Sigue visible en su propio KPI.
"""
import re

from app import dashboard


COLS_COMPLETAS = {
    "ventas": {"folio", "fecha", "rut_cliente", "tipo_documento", "fecha_pago",
               "dias_pago", "monto_total", "monto_total_ajustado",
               "razon_social_receptor"},
    "clientes": {"rut_cliente", "razon_social", "estado"},
}


class FilaTolerante(dict):
    """Fila que no se queja de la columna que le pidan: acá importa el SQL."""

    def __missing__(self, clave):
        return 0


class CursorEspia:
    """Guarda el SQL que recibe y devuelve filas vacías."""

    def __init__(self):
        self.sqls = []

    def execute(self, sql, params=None):
        self.sqls.append(sql)

    def fetchall(self):
        return []

    def fetchone(self):
        return FilaTolerante()


def _sin_espacios(s):
    return re.sub(r"\s+", " ", s)


# ─── El filtro en sí ──────────────────────────────────────────────────────────

def test_con_saldo_usa_el_monto_ajustado_cuando_existe():
    """Con NC, el saldo real es el ajustado: una anulada queda en cero."""
    f = dashboard.con_saldo(COLS_COMPLETAS)
    assert "monto_total_ajustado" in f
    assert f.endswith("> 0")


def test_con_saldo_cae_al_monto_total_si_no_hay_ajustado():
    cols = {"ventas": {"monto_total"}, "clientes": set()}
    f = dashboard.con_saldo(cols)
    assert f == "v.monto_total > 0"


# ─── Cada consulta de cobranza lo aplica ──────────────────────────────────────

def test_resumen_filtra_las_facturas_sin_saldo():
    cur = CursorEspia()
    dashboard.q_resumen(cur, COLS_COMPLETAS, {"ventas", "clientes"})
    cobranza = [s for s in cur.sqls if "fecha_pago IS NULL" in s]
    assert cobranza, "q_resumen no consultó la cobranza"
    for sql in cobranza:
        assert "monto_total_ajustado, v.monto_total) > 0" in _sin_espacios(sql), sql


def test_morosos_filtra_las_facturas_sin_saldo():
    cur = CursorEspia()
    dashboard.q_morosos(cur, COLS_COMPLETAS)
    assert "monto_total_ajustado, v.monto_total) > 0" in _sin_espacios(cur.sqls[0])


def test_por_cobrar_filtra_las_facturas_sin_saldo():
    cur = CursorEspia()
    dashboard.q_por_cobrar(cur, COLS_COMPLETAS)
    assert "monto_total_ajustado, v.monto_total) > 0" in _sin_espacios(cur.sqls[0])


def test_cobranza_filtra_las_facturas_sin_saldo():
    """La que calculaba los 489 días de VDT."""
    cur = CursorEspia()
    dashboard.q_cobranza(cur, COLS_COMPLETAS, {"ventas", "clientes"})
    assert "monto_total_ajustado, v.monto_total) > 0" in _sin_espacios(cur.sqls[0])


def test_cobrar_hoy_deja_fuera_a_los_incobrables():
    """Castigar es dejar de cobrar: no puede seguir en la lista de cobro."""
    cur = CursorEspia()
    dashboard.q_cobranza(cur, COLS_COMPLETAS, {"ventas", "clientes"})
    assert "<> 'incobrable'" in _sin_espacios(cur.sqls[0])


def test_cobranza_no_rompe_si_clientes_no_tiene_estado():
    """Una base sin la columna `estado` no debe hacer caer el panel."""
    cols = {
        "ventas": COLS_COMPLETAS["ventas"],
        "clientes": {"rut_cliente", "razon_social"},
    }
    cur = CursorEspia()
    dashboard.q_cobranza(cur, cols, {"ventas", "clientes"})
    sql = _sin_espacios(cur.sqls[0])
    assert "COALESCE(NULL, '') <> 'incobrable'" in sql
