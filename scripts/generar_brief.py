#!/usr/bin/env python3
"""Genera el brief diario de Zigurat (solo lectura) y lo guarda en briefs/.

Uso:
    python scripts/generar_brief.py
"""
import sys
from datetime import date
from pathlib import Path

from _console import force_utf8

force_utf8()

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    print("ERROR: falta psycopg2. Instala con: pip install psycopg2-binary")
    sys.exit(1)

# Permite importar app.* al ejecutar como script suelto.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DB_URL, PROJECT_ROOT  # noqa: E402
from app.briefing import data, render, salud  # noqa: E402

import json                                     # noqa: E402
import os                                       # noqa: E402
import subprocess                               # noqa: E402
from datetime import datetime                   # noqa: E402

LOG_NUBE = PROJECT_ROOT / "logs" / "sync_nube.log"
# Misma carpeta que usa scripts/backup_db.py (ahí deja _estado.json).
BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", r"C:\Users\cdela\OneDrive\Backups\zigurat-db"))


def _leer_log_nube():
    try:
        return LOG_NUBE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _ultimo_backup_ok():
    """Fecha del último backup exitoso según _estado.json, o None."""
    try:
        estado = json.loads((BACKUP_DIR / "_estado.json").read_text(encoding="utf-8"))
        return datetime.fromisoformat(estado["ultimo_ok"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"AVISO: no se pudo leer el estado del backup: {e}")
        return None


def _git_status():
    """Líneas de `git status --porcelain`, o None si git no respondió."""
    try:
        proc = subprocess.run(["git", "status", "--porcelain"], cwd=str(PROJECT_ROOT),
                              capture_output=True, text=True, timeout=30,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"AVISO: git status falló: {e}")
        return None
    return proc.stdout.splitlines() if proc.returncode == 0 else None


def _salud(cur):
    """Semáforo del sistema. Solo lee: el brief nunca modifica la BD."""
    return [
        salud.chequear_backup(_ultimo_backup_ok()),
        salud.chequear_nube(_leer_log_nube()),
        salud.chequear_atribucion(cur),
        salud.chequear_git(_git_status()),
    ]


def _recolectar(cur):
    """Junta todas las secciones del brief en un dict."""
    return {
        "salud": _salud(cur),
        "umbral_vencidas": 30,
        "umbral_reciente": 7,
        "umbral_inactivos": 60,
        "cobranza": data.resumen_cobranza(cur),
        "top_deudores": data.top_deudores(cur, limite=5),
        "vencidas": data.facturas_vencidas(cur, dias=30),
        "cobrado_reciente": data.cobrado_reciente(cur, dias=7),
        "ventas_periodo": data.ventas_periodo(cur, dias=7),
        "inactivos": data.clientes_inactivos(cur, dias=60),
        "margenes": data.margenes_por_formato(cur),
    }


def main():
    try:
        conn = psycopg2.connect(DB_URL, cursor_factory=RealDictCursor)
    except psycopg2.OperationalError as e:
        print(f"ERROR: no se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            brief = _recolectar(cur)
    finally:
        conn.close()

    md = render.render_markdown(brief)

    destino_dir = PROJECT_ROOT / "briefs"
    destino_dir.mkdir(exist_ok=True)
    destino = destino_dir / f"{date.today().isoformat()}.md"
    destino.write_text(md, encoding="utf-8")

    print(md)
    print(f"\nBrief guardado en: {destino}")


if __name__ == "__main__":
    main()
