"""Semáforo de salud del sistema para el brief diario.

Cada chequeo devuelve {"nombre", "nivel", "detalle"} con nivel ok/alerta/falla.
Las funciones de evaluación son puras (reciben texto, fechas o conteos); solo
`chequear_atribucion` toca la BD, y con un SELECT.

Por qué existe: entre sep y nov de 2026 la nube estuvo caída 80 días y 90
facturas quedaron fuera del dinero por cerveza, y ninguna de las dos cosas se
vio. Los errores "no fatales" se anotaban en logs que nadie abre. El brief es lo
único que se lee todos los días, así que el aviso va ahí.
"""
import re
from datetime import date, datetime

ICONOS = {"ok": "✅", "alerta": "⚠️", "falla": "❌"}

# La nube se sincroniza a diario a las 07:15. Un día de atraso se tolera (el
# brief corre a las 07:00, antes del sync de ese día).
DIAS_MAX_SIN_NUBE = 1
# El backup corre a diario a las 22:00; 26 horas da margen sin dejar pasar un
# día perdido.
HORAS_MAX_SIN_BACKUP = 26
# Archivos que se generan solos y no son trabajo pendiente de nadie.
PREFIJOS_AUTOGENERADOS = ("briefs/",)

RE_SYNC_OK = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) [\d:]+\] Sync OK", re.MULTILINE)

SQL_ATRIBUCION = """
SELECT
  (SELECT count(*) FROM ventas v
    WHERE NOT EXISTS (SELECT 1 FROM atribucion_documento a
                       WHERE a.folio::text = v.folio::text
                         AND a.tipo_documento::text = v.tipo_documento::text)
  ) AS pendientes,
  (SELECT count(*) FROM atribucion_documento
    WHERE motivo = 'linea_desconocida') AS desconocidas
"""


def _chequeo(nombre, nivel, detalle):
    return {"nombre": nombre, "nivel": nivel, "detalle": detalle}


def chequear_nube(texto_log, hoy=None):
    """Días desde el último 'Sync OK' en logs/sync_nube.log."""
    hoy = hoy or date.today()
    fechas = RE_SYNC_OK.findall(texto_log or "")
    if not fechas:
        return _chequeo("Nube (teléfono)", "falla", "no hay ningún sync exitoso en el log")

    ultimo = date.fromisoformat(fechas[-1])
    dias = (hoy - ultimo).days
    if dias <= DIAS_MAX_SIN_NUBE:
        return _chequeo("Nube (teléfono)", "ok", f"último sync {ultimo.isoformat()}")
    return _chequeo("Nube (teléfono)", "falla",
                    f"sin sync desde {ultimo.isoformat()} ({dias} días): "
                    "el teléfono muestra datos viejos. Ver logs/sync_nube.log")


def chequear_backup(ultimo, ahora=None):
    """`ultimo` es el datetime del backup más reciente, o None si no hay."""
    ahora = ahora or datetime.now()
    if ultimo is None:
        return _chequeo("Backup BD", "falla", "no se encontró ningún backup")

    horas = (ahora - ultimo).total_seconds() / 3600
    cuando = ultimo.strftime("%Y-%m-%d %H:%M")
    if horas <= HORAS_MAX_SIN_BACKUP:
        return _chequeo("Backup BD", "ok", f"último {cuando}")
    return _chequeo("Backup BD", "falla", f"el último es del {cuando} ({horas / 24:.0f} días)")


def evaluar_atribucion(pendientes, desconocidas):
    """Facturas sin dinero por cerveza calculado y documentos con nombres nuevos."""
    if pendientes:
        return _chequeo("Dinero por cerveza", "falla",
                        f"{pendientes} facturas sin atribución: correr "
                        "python scripts/calcular_atribucion.py")
    if desconocidas:
        return _chequeo("Dinero por cerveza", "alerta",
                        f"{desconocidas} documentos con nombres que no reconozco. "
                        "Verlos con python scripts/calcular_atribucion.py --simular")
    return _chequeo("Dinero por cerveza", "ok", "todas las facturas atribuidas")


def chequear_atribucion(cur):
    cur.execute(SQL_ATRIBUCION)
    fila = cur.fetchone()
    return evaluar_atribucion(int(fila["pendientes"]), int(fila["desconocidas"]))


def chequear_git(lineas_porcelain):
    """Salida de `git status --porcelain` en líneas, o None si git no respondió."""
    if lineas_porcelain is None:
        return _chequeo("Git", "alerta", "no se pudo consultar git status")

    # El formato porcelain es "XY ruta": dos letras de estado y un espacio.
    pendientes = [l for l in lineas_porcelain
                  if l.strip() and not l[3:].startswith(PREFIJOS_AUTOGENERADOS)]
    if not pendientes:
        return _chequeo("Git", "ok", "sin trabajo sin commitear")
    return _chequeo("Git", "alerta",
                    f"{len(pendientes)} archivos sin commitear (puede ser trabajo "
                    "de otro agente: revisar antes de tocar)")
