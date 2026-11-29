# tests/test_briefing_salud.py
"""Semáforo de salud del brief diario.

Existe porque entre sep y nov de 2026 dos cosas se quedaron atrás sin que nadie
lo notara: la nube estuvo caída 80 días (el error se anotaba como "no fatal" en
un log que nadie lee) y la atribución de ingreso no se recalculó para 90
facturas importadas por consola. Ambas cosas eran visibles en datos que ya
existían; faltaba ponerlas donde se leen todos los días.
"""
from datetime import date, datetime

from app.briefing import salud

LOG_OK = """[2026-09-08 14:38:46] Sync OK en 38.9s: clientes=69
[2026-09-09 08:15:10] Sync OK en 8.0s: clientes=69
"""
LOG_CAIDA = LOG_OK + """
[2026-09-10 19:39:41] ERROR (no fatal para el pipeline): SSL connection has been closed unexpectedly

[2026-11-29 07:39:26] ERROR (no fatal para el pipeline): SSL connection has been closed unexpectedly
"""


# ─── Nube ─────────────────────────────────────────────────────────────────────

def test_nube_al_dia_es_ok():
    r = salud.chequear_nube(LOG_OK, hoy=date(2026, 9, 9))
    assert r["nivel"] == "ok"


def test_nube_caida_dice_desde_cuando_y_cuantos_dias():
    r = salud.chequear_nube(LOG_CAIDA, hoy=date(2026, 11, 28))
    assert r["nivel"] == "falla"
    assert "2026-09-09" in r["detalle"]
    assert "80 días" in r["detalle"]


def test_nube_sin_log_es_falla_y_no_revienta():
    r = salud.chequear_nube("", hoy=date(2026, 11, 29))
    assert r["nivel"] == "falla"


# ─── Backup ───────────────────────────────────────────────────────────────────

def test_backup_de_anoche_es_ok():
    r = salud.chequear_backup(datetime(2026, 11, 28, 22, 0),
                              ahora=datetime(2026, 11, 29, 7, 0))
    assert r["nivel"] == "ok"


def test_backup_de_hace_tres_dias_es_falla():
    r = salud.chequear_backup(datetime(2026, 11, 26, 22, 0),
                              ahora=datetime(2026, 11, 29, 7, 0))
    assert r["nivel"] == "falla"


def test_sin_backup_es_falla():
    assert salud.chequear_backup(None, ahora=datetime(2026, 11, 29))["nivel"] == "falla"


# ─── Atribución ───────────────────────────────────────────────────────────────

def test_atribucion_al_dia_es_ok():
    assert salud.evaluar_atribucion(pendientes=0, desconocidas=0)["nivel"] == "ok"


def test_facturas_sin_atribuir_es_falla_con_el_conteo():
    r = salud.evaluar_atribucion(pendientes=90, desconocidas=0)
    assert r["nivel"] == "falla"
    assert "90" in r["detalle"]


def test_nombres_desconocidos_es_alerta_y_dice_como_verlos():
    r = salud.evaluar_atribucion(pendientes=0, desconocidas=3)
    assert r["nivel"] == "alerta"
    assert "calcular_atribucion.py --simular" in r["detalle"]


def test_atribucion_lee_los_conteos_de_la_base():
    class CursorFalso:
        def execute(self, sql, params=None):
            self.sql = sql

        def fetchone(self):
            return {"pendientes": 2, "desconocidas": 1}

    r = salud.chequear_atribucion(CursorFalso())
    assert r["nivel"] == "falla"


# ─── Git ──────────────────────────────────────────────────────────────────────

def test_repo_limpio_es_ok():
    assert salud.chequear_git([])["nivel"] == "ok"


def test_archivos_sin_commitear_es_alerta():
    r = salud.chequear_git([" M app/dashboard.py", "?? scripts/nuevo.py"])
    assert r["nivel"] == "alerta"
    assert "2" in r["detalle"]


def test_los_briefs_no_cuentan_como_trabajo_pendiente():
    """El brief se escribe solo cada mañana: contarlo dejaría el semáforo en
    amarillo todos los días y la alerta dejaría de leerse."""
    r = salud.chequear_git(["?? briefs/2026-11-29.md"])
    assert r["nivel"] == "ok"


def test_git_que_no_responde_es_alerta_y_no_revienta():
    assert salud.chequear_git(None)["nivel"] == "alerta"
