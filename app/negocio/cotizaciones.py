"""Consulta y registro transaccional de cotizaciones; fuera del agente del chat."""

import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import PureWindowsPath

from .cotizaciones_parseo import normalizar

PAGINA = 50
CAMPOS_VERSION = ("proveedor", "folio", "fecha_emision", "fecha_vencimiento", "vigencia_dias", "vigencia_texto",
                   "moneda", "neto", "iva", "total", "lineas")
CAMPOS_LINEA = ("descripcion", "sku", "unidad", "cantidad", "peso_presentacion_kg",
                "precio_unitario", "importe", "descuento", "descuento_tipo",
                "moneda_original", "precio_original", "tipo_cambio", "alternativa")
ORDEN = "COALESCE(c.fecha_emision, c.fecha_recepcion) DESC, c.id DESC"
BUSCAR_LINEA = """(
    translate(lower(l.descripcion), 'áéíóúüñ', 'aeiouun') LIKE %s OR lower(l.sku) LIKE %s
)"""


def _serializar(valor):
    if isinstance(valor, Decimal):
        return format(valor.normalize(), "f")
    if isinstance(valor, date):
        return valor.isoformat()
    raise TypeError(f"Tipo de cotización no serializable: {type(valor).__name__}")


def huella_version(datos):
    campos = {k: datos.get(k) for k in CAMPOS_VERSION}
    campos["proveedor"] = normalizar(campos["proveedor"])
    campos["folio"] = re.sub(r"[.\s]", "", campos["folio"]).upper()
    if not campos["fecha_emision"]:
        campos["fecha_recepcion"] = datos.get("fecha_recepcion")
    contenido = json.dumps(campos, sort_keys=True, default=_serializar, ensure_ascii=False)
    return hashlib.sha256(contenido.encode()).hexdigest()


def pendiente(datos):
    lineas = datos.get("lineas") or []
    if not lineas:
        return True
    if all(linea.get("alternativa") for linea in lineas):
        return False
    importes = [linea.get("importe") for linea in lineas]
    neto, iva, total = (datos.get(k) for k in ("neto", "iva", "total"))
    if neto is None or total is None or any(i is None for i in importes):
        return True
    # Algunos documentos redondean al peso por línea o por documento.
    if abs(sum(importes) - neto) > len(importes):
        return True
    return iva is not None and abs(neto + iva - total) > 1


def fuente_pdf(titulo, contenido):
    huella = hashlib.sha256(contenido).hexdigest()
    return dict(clave=f"pdf:{huella}", tipo="pdf", titulo=PureWindowsPath(titulo).name[:240],
                sha256=huella, pdf=contenido)


def fuente_gmail(gmail_id, titulo, adjunto=False, **datos):
    if not re.fullmatch(r"[0-9a-f]{12,32}", gmail_id):
        raise ValueError("Identificador de Gmail inválido.")
    huella = hashlib.sha256(titulo.encode()).hexdigest()
    tipo = "adjunto" if adjunto else "correo"
    return dict(clave=f"{tipo}:{gmail_id}:{huella}", tipo=tipo, titulo=titulo[:240],
                gmail_id=gmail_id, **datos)


def _registrar_version(cur, datos):
    huella = huella_version(datos)
    clave_folio = re.sub(r"[.\s]", "", datos["folio"]).upper()
    cur.execute("""
        INSERT INTO cotizaciones (proveedor, folio, huella_version, fecha_emision, fecha_recepcion,
                                  fecha_vencimiento, vigencia_dias, vigencia_texto, moneda, neto, iva, total,
                                  detalle_pendiente)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (huella_version) DO NOTHING RETURNING id
    """, (datos["proveedor"], clave_folio, huella, datos.get("fecha_emision"),
          datos.get("fecha_recepcion"), datos.get("fecha_vencimiento"), datos.get("vigencia_dias"), datos.get("vigencia_texto"),
          datos["moneda"], datos.get("neto"), datos.get("iva"), datos.get("total"), pendiente(datos)))
    fila = cur.fetchone()
    if not fila:
        cur.execute("SELECT id FROM cotizaciones WHERE huella_version = %s", (huella,))
        return cur.fetchone()["id"], False
    version = fila["id"]
    filas = ((version, posicion, *(linea.get(c) for c in CAMPOS_LINEA[:-1]),
              bool(linea.get("alternativa"))) for posicion, linea in enumerate(datos.get("lineas") or [], 1))
    cur.executemany("""
        INSERT INTO cotizacion_lineas (cotizacion_id, posicion, descripcion, sku, unidad, cantidad,
            peso_presentacion_kg, precio_unitario, importe, descuento, descuento_tipo,
            moneda_original, precio_original, tipo_cambio, alternativa)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, filas)
    return version, True


def _vincular_aviso(cur, datos):
    """Un aviso solo se asocia a un PDF cuando importe y proximidad coinciden."""
    fecha = datos.get("fecha_recepcion")
    if not fecha or datos.get("total") is None:
        return None
    cur.execute("""
        SELECT id FROM cotizaciones
        WHERE proveedor = %s AND folio = %s AND total = %s
          AND fecha_emision BETWEEN %s::date - 3 AND %s::date
        LIMIT 2
    """, (datos["proveedor"], datos["folio"], datos["total"], fecha, fecha))
    candidatos = cur.fetchall()
    return candidatos[0]["id"] if len(candidatos) == 1 else None


def _vincular_extraccion_parcial(cur, datos):
    if datos.get("lineas") or not datos.get("fecha_emision") or datos.get("total") is None:
        return None
    cur.execute("""
        SELECT c.id FROM cotizaciones c WHERE c.proveedor = %s AND c.folio = %s
          AND c.fecha_emision = %s AND c.moneda = %s AND c.total = %s
          AND EXISTS (SELECT 1 FROM cotizacion_lineas l WHERE l.cotizacion_id = c.id)
        LIMIT 2
    """, (datos["proveedor"], datos["folio"], datos["fecha_emision"], datos["moneda"], datos["total"]))
    candidatos = cur.fetchall()
    return candidatos[0]["id"] if len(candidatos) == 1 else None


def _mover_aviso(cur, version, datos):
    """Si el PDF llegó después del aviso, conserva el aviso como fuente del PDF."""
    if not datos.get("fecha_emision") or datos.get("total") is None:
        return
    cur.execute("""
        SELECT id FROM cotizaciones
        WHERE proveedor = %s AND folio = %s AND total = %s AND fecha_emision IS NULL
          AND fecha_recepcion BETWEEN %s::date AND %s::date + 3
        LIMIT 2
    """, (datos["proveedor"], datos["folio"], datos["total"], datos["fecha_emision"], datos["fecha_emision"]))
    avisos = cur.fetchall()
    if len(avisos) == 1:
        previo = avisos[0]["id"]
        cur.execute("UPDATE cotizacion_fuentes SET cotizacion_id = %s WHERE cotizacion_id = %s", (version, previo))
        cur.execute("DELETE FROM cotizaciones WHERE id = %s", (previo,))


def registrar(cur, datos, fuente):
    # Una única transacción evita versiones duplicadas al importar desde la UI y CLI.
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('zigurat cotizaciones'))")
    cur.execute("SELECT cotizacion_id FROM cotizacion_fuentes WHERE clave = %s", (fuente["clave"],))
    existente = cur.fetchone()
    if existente:
        return existente["cotizacion_id"], False, False
    datos = {**datos, "folio": re.sub(r"[.\s]", "", datos["folio"]).upper()}
    aviso = fuente["tipo"] == "correo"
    version = _vincular_aviso(cur, datos) if aviso else _vincular_extraccion_parcial(cur, datos)
    version, nueva = (version, False) if version is not None else _registrar_version(cur, datos)
    cur.execute("""
        INSERT INTO cotizacion_fuentes (cotizacion_id, clave, tipo, titulo, fecha_recepcion,
                                        vencimiento_informado, gmail_id, sha256, pdf)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (version, fuente["clave"], fuente["tipo"], fuente["titulo"], fuente.get("fecha_recepcion"),
          fuente.get("vencimiento_informado"), fuente.get("gmail_id"), fuente.get("sha256"), fuente.get("pdf")))
    if not aviso:
        _mover_aviso(cur, version, datos)
    return version, nueva, True


def filtros_listado(parametros):
    try:
        pagina = int(parametros.get("pagina", ["1"])[0])
        desde = date.fromisoformat(parametros["desde"][0]) if parametros.get("desde") else None
        hasta = date.fromisoformat(parametros["hasta"][0]) if parametros.get("hasta") else None
    except ValueError as error:
        raise ValueError("Fecha o página inválida.") from error
    if not 1 <= pagina <= 10000:
        raise ValueError("Página fuera de rango.")
    if desde and hasta and desde > hasta:
        raise ValueError("La fecha inicial es posterior a la fecha final.")
    return dict(pagina=pagina, desde=desde, hasta=hasta,
                buscar=parametros.get("q", [""])[0].strip()[:120])


def listar(cur, pagina=1, desde=None, hasta=None, buscar=""):
    termino = "%" + re.sub(r"([\\%_])", r"\\\1", normalizar(buscar)) + "%"
    fecha = "COALESCE(c.fecha_emision, c.fecha_recepcion)"
    condiciones, valores = [], []
    for operador, limite in ((">=", desde), ("<=", hasta)):
        if limite:
            condiciones.append(f"{fecha} {operador} %s")
            valores.append(limite)
    if buscar:
        condiciones.append(f"""(
            translate(lower(c.proveedor), 'áéíóúüñ', 'aeiouun') LIKE %s OR lower(c.folio) LIKE %s
            OR EXISTS (
                SELECT 1 FROM cotizacion_lineas l WHERE l.cotizacion_id = c.id AND {BUSCAR_LINEA}
            )
        )""")
        valores.extend([termino] * 4)
    where = " WHERE " + " AND ".join(condiciones) if condiciones else ""
    cur.execute(f"""
        SELECT c.id, c.proveedor, c.folio, c.fecha_emision, c.fecha_recepcion, c.fecha_vencimiento,
               c.vigencia_dias, c.vigencia_texto, c.moneda, c.total, c.detalle_pendiente
        FROM cotizaciones c{where} ORDER BY {ORDEN} LIMIT %s OFFSET %s
    """, (*valores, PAGINA + 1, (pagina - 1) * PAGINA))
    filas = cur.fetchall()
    resultados = filas[:PAGINA]
    if buscar and resultados:
        _adjuntar_coincidencias(cur, resultados, termino)
    return dict(cotizaciones=resultados, pagina=pagina, hay_mas=len(filas) > PAGINA)


def _adjuntar_coincidencias(cur, cotizaciones, termino):
    por_id = {fila["id"]: fila for fila in cotizaciones}
    cur.execute(f"""
        SELECT * FROM (
            SELECT l.cotizacion_id, l.descripcion, l.precio_unitario, l.moneda_original, l.precio_original,
                   l.peso_presentacion_kg, row_number() OVER (PARTITION BY l.cotizacion_id ORDER BY l.posicion) AS orden
            FROM cotizacion_lineas l WHERE l.cotizacion_id = ANY(%s) AND {BUSCAR_LINEA}
        ) encontradas WHERE orden <= 4 ORDER BY cotizacion_id, orden
    """, (list(por_id), termino, termino))
    for linea in cur.fetchall():
        por_id[linea["cotizacion_id"]].setdefault("coincidencias", []).append(linea)


def detalle(cur, version):
    cur.execute("SELECT * FROM cotizaciones WHERE id = %s", (version,))
    registro = cur.fetchone()
    if registro is None:
        return None
    cur.execute("SELECT * FROM cotizacion_lineas WHERE cotizacion_id = %s ORDER BY posicion", (version,))
    registro["lineas"] = cur.fetchall()
    cur.execute("""
        SELECT id, tipo, titulo, fecha_recepcion, vencimiento_informado, gmail_id, pdf IS NOT NULL AS tiene_pdf
        FROM cotizacion_fuentes WHERE cotizacion_id = %s ORDER BY id
    """, (version,))
    registro["fuentes"] = cur.fetchall()
    cur.execute(f"""
        SELECT c.id, c.fecha_emision, c.fecha_recepcion, c.total
        FROM cotizaciones c WHERE c.proveedor = %s AND c.folio = %s AND c.id <> %s
        ORDER BY {ORDEN}
    """, (registro["proveedor"], registro["folio"], version))
    registro["versiones"] = cur.fetchall()
    return registro


def obtener_pdf(cur, fuente_id):
    cur.execute("SELECT pdf FROM cotizacion_fuentes WHERE id = %s AND pdf IS NOT NULL", (fuente_id,))
    fila = cur.fetchone()
    return bytes(fila["pdf"]) if fila else None
