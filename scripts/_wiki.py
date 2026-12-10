"""Pone al día las fichas de la wiki después de que un script mueve la base.

POR QUE EXISTE
--------------
Hasta el 2026-12-09 solo el dashboard llamaba a `wiki_update.py`. Un sync o una
conciliación corridos por consola dejaban la ficha del cliente con su deuda
vieja — y esa ficha es la que lee `/perfil-cliente` y la que mira el socio
antes de salir a cobrar. El 8-dic Le Bistrot pagó sus dos facturas y al día
siguiente seguía figurando entre los morosos con $76.595.

Es el mismo encadenado que `sync_db.recalcular_atribucion()`, y existe por la
misma razón: una capa derivada que no se entera sola de que la base cambió.

NUNCA BLOQUEA
-------------
Cuando esto corre, la plata ya quedó guardada. Si la wiki falla se avisa y
nada más: una ficha desactualizada se arregla volviendo a correrla, pero un
pipeline que se cae a mitad deja la base a medio escribir.
"""
import subprocess
import sys
from pathlib import Path

try:
    from _console import force_utf8          # ejecutado como script
except ImportError:
    from scripts._console import force_utf8  # importado como paquete (tests)

TIMEOUT_SEG = 300


def actualizar_fichas(ruts, origen, ejecutar=subprocess.run):
    """Regenera las fichas de esos RUTs. Retorna True si quedaron al día.

    `ejecutar` se inyecta para poder probar esto sin levantar un proceso.
    """
    ruts = [r for r in dict.fromkeys(ruts) if r]   # sin repetidos, sin vacíos
    if not ruts:
        return True

    # La consola se configura acá y no solo en el script que llama: este
    # enganche corre DESPUES de escribir la plata, y una flecha impresa en una
    # consola cp1252 bastaba para matar el proceso con la conciliacion ya
    # guardada. Un aviso no puede voltear lo que vino a avisar.
    force_utf8()

    script = Path(__file__).resolve().parent / "wiki_update.py"
    print(f"\n→ Actualizando la wiki ({len(ruts)} cliente(s))...")
    try:
        proc = ejecutar(
            [sys.executable, str(script), "--ruts", ",".join(ruts),
             "--origen", origen],
            capture_output=True, text=True, timeout=TIMEOUT_SEG,
            encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f"⚠  No se pudo actualizar la wiki: {e}")
        return False

    if proc.returncode == 0:
        print(f"✅ {len(ruts)} ficha(s) de cliente actualizada(s).")
        return True

    salida = (proc.stderr or proc.stdout or "").strip().splitlines()
    print(f"⚠  La wiki no se actualizó: {salida[-1] if salida else 'sin salida'}")
    return False
