#!/usr/bin/env python3
"""
sync_compras.py — Zigurat ERP
Procesa XMLs DTE en facturas-compras/:
  - Proveedor insumos → actualiza precio_neto_unitario en maestro_insumos
  - Proveedor gasto   → inserta en gastos_operativos
  - Proveedor desconocido → warning, se omite

Idempotente: registra archivos procesados en facturas-compras/.procesados.json.

Uso: python scripts/sync_compras.py
"""
import os, sys, json, re
from pathlib import Path
import xml.etree.ElementTree as ET

try:
    from _console import force_utf8          # ejecutado como script
except ImportError:
    from scripts._console import force_utf8  # importado como paquete (tests, dashboard)

force_utf8()

try:
    import psycopg2
except ImportError:
    print("ERROR: Falta psycopg2. Instala con: pip install psycopg2-binary")
    sys.exit(1)


def _load_env():
    env_file = Path(__file__).parent.parent / ".env"
    if env_file.exists():
        with open(env_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

_load_env()

DB_CONFIG = {
    "host":     os.environ.get("DB_HOST", "localhost"),
    "port":     int(os.environ.get("DB_PORT", 5432)),
    "dbname":   os.environ.get("DB_NAME", "dte_facturas_chile"),
    "user":     os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", ""),
}

CARPETA = Path(__file__).parent.parent / "facturas-compras"
# Documentos recibidos que NO son una compra: 52 = guía de despacho.
TIPOS_NO_COMPRA = {"52"}
LOG_PROCESADOS = CARPETA / ".procesados.json"

# RUT → nombre legible. Sus ítems se mapean a maestro_insumos.
PROVEEDORES_INSUMOS = {
    "76045387-0": "Mundo Cervecero",
    "76448126-7": "Almacén Cervecero",
    "77103092-0": "Petainer Chile",       # barriles — sin mapeo de items por ahora
    "77755083-7": "Bucarest",             # principal proveedor de maltas base (30 días)
    "76518077-5": "MACC SPA",             # maltas, lúpulos, adjuntos, clarificantes
    "76069212-3": "Gourmet Select",       # adjuntos especiales (nibs cacao, etc.)
    "76013386-8": "Clean Ice SA",         # CO2
    "77380521-0": "Lúdico",               # café en grano para la Stout Café/Cacao
    "77834206-5": "Distribuidora Bali",   # CO2, alternativa a Clean Ice (desde ago-2026)
}

# RUT → (nombre legible, categoría). Sus documentos van a gastos_operativos.
PROVEEDORES_GASTOS = {
    "5826311-7": ("Rubén Bustamante Ferrer", "servicios"),  # servicio de enlatado
    "79706120-4": ("Esmax Red", "combustible"),            # diésel Aramco
    "76052927-3": ("Autopista Nueva Vespucio Sur", "transporte"),
    "96945440-8": ("Autopista Central",             "transporte"),
    "76496130-7": ("Costanera Norte",               "transporte"),
    "77630439-5": ("Operadora Sistemas Electronicos", "transporte"),  # peajes Stgo-San Antonio
    "76989164-1": ("Bonta Publicidad",              "servicios"),     # etiquetas e impresión
    "97023000-9": ("Banco Itau Chile",              "servicios"),     # comisiones bancarias
    "76120331-2": ("Comercial CL",                  "combustible"),   # diésel
    # El gas de producción va en "servicios" porque el modelo de costos lo
    # agrupa con agua y luz ($185.000/lote de servicios variables), no con el
    # diésel del furgón.
    "76747198-K": ("Central Gas",                   "servicios"),
    "76676921-7": ("Quezada, Quiroga, Yagnam y Cía", "transporte"),   # mecánico del furgón
    "77983419-0": ("Comercializadora M.I.F.",       "marketing"),     # polerones con logo
    # Retail variado (ferretería, repuestos, seguridad): sin categoría propia
    # porque lo que se compra ahí cambia en cada factura.
    "76568660-1": ("Easy Retail",                   "otros"),
    # Proveedores nuevos de ago-nov 2026, clasificados por los ítems de sus
    # facturas al cargar ese período (2026-11-29).
    "76199121-3": ("Distribuidora Río Serrano",     "combustible"),   # diésel
    "96875230-8": ("Ruta del Maipo",                "transporte"),    # peajes TAG
    "77436157-K": ("Sergfrío",                      "servicios"),     # reparación del chiller
    "77953990-3": ("Comercial Grantech",            "otros"),         # balanza de 200 kg
    # Cáscara de arroz (ayuda de filtrado en la maceración): no está en
    # maestro_insumos, así que va como insumo varios hasta que entre a una receta.
    "76116573-9": ("Lombrichile",                   "insumos varios"),
}

# Substring del NmbItem (lowercase) → (nombre en maestro_insumos, unidades_por_paquete)
# precio_neto_unitario = PrcItem / unidades_por_paquete
#
# EL ORDEN IMPORTA: gana la primera clave que calce como substring, así que una
# variante con formato va SIEMPRE antes que la clave corta que la contiene
# ("acido fosforico 250ml" antes que "acido fosforico"; si no, el frasco chico
# se guardaría al precio por ml de la botella de 1 litro, menos de la mitad).
ITEM_MAP = {
    # ── Almacén Cervecero ──────────────────────────────────────────────────────
    "fermoale ay4":           ("Levadura AY4",                        500),   # saco 500gr
    "lev500gr us-05":         ("Levadura US-05",                      500),   # saco 500gr
    "pinnacle american ale":  ("Levadura Pinnacle",                   500),   # saco 500gr
    "lupulo100gr magnum":     ("Lupulo Magnum",                       100),   # bolsa 100gr
    "lupulo1kg magnum":       ("Lupulo Magnum",                      1000),   # bolsa 1kg
    "polyclar brewbrite":     ("Clarificante Polyclar coccion",        100),
    "polyclar10":             ("Clarificante Polyclar 10 maduracion",  100),
    "spindasol sb3 1 kilo":   ("Clarificante SB3 maduracion",        1000),   # 1L = 1000ml
    "spindasol sb3 10k":      ("Clarificante SB3 maduracion",       10000),   # 10L = 10000ml
    "endozym aldc":           ("Endozym ALDC",                          1),   # unidad (1L aprox)
    # maltas Almacén (sacos 25kg, "MD S" = molido doble saco)
    "aroma 150 md s":         ("Malta Arome",                         25),
    "cara 50 md s":           ("Malta Cara 50 / Ruby",                25),
    "biscuit 50 md s":        ("Malta Biscuit",                       25),

    # ── Mundo Cervecero (precios por kg directamente) ─────────────────────────
    "malta chocolate":        ("Malta Chocolate",                        1),
    "malta caraaroma":        ("Malta Cara Aroma",                       1),
    "trigo malteado claro":   ("Trigo Malteado claro",                   1),
    "trigo malteado best malz": ("Trigo Malteado claro",                 1),
    "dextrosa":               ("Dextrosa",                               1),
    "cara ruby":              ("Malta Cara 50 / Ruby",                   1),
    # La Caramelo 15 reemplaza a la Cara Ruby de Castle Malting y a la Cara 50
    # de Malta MD: las dos se agotaron (confirmado por el productor, 2026-12-07).
    "malta caramelo 15":      ("Malta Caramelo 15",                      1),
    # Mundo Cervecero escribe estas tres distinto que MACC, y por eso su precio
    # no se refrescaba: la plata entraba como gasto "insumos varios" y la receta
    # seguia costeando con el precio viejo del otro proveedor.
    "cebada en laminas":      ("Hojuela de Cebada",                      1),
    "cebada tostada":         ("Cebada Tostada",                         1),
    "carafa special":         ("Malta Carafa 2",                         1),
    # La avena de Mundo Cervecero NO se mapea, y no es un olvido: la factura la
    # cobra "Avena" tanto por kilo (f31726, $1.260,50/kg) como por saco de 4,5 kg
    # ("C/u", $5.672,27 = los mismos $1.260,50/kg). El nombre es identico en los
    # dos casos y ITEM_MAP no ve UnmdItem, asi que una clave "avena" dividiria el
    # precio por kilo entre 4,5. Queda como gasto "insumos varios".

    # ── Bucarest (bolsas de 25 kg, PrcItem = precio por bolsa) ───────────────
    "malta uma - pilsen":     ("Malta Pilsen",                          25),
    "malta uma - pale ale":   ("Malta Pale Ale",                        25),
    "malta uma - munich":     ("Malta Munich",                          25),
    "malta uma - caradex":    ("Malta Caradex",                         25),
    "malta uma - extra pale": ("Malta Extra Pale Ale",                  25),
    # Lúpulos de la APA. La cotización EST-001804 (04-dic) los vende por kilo
    # ("Lupulo Chinook - CLS", "Lupulo Centennial - YCH - Cosecha 25"…) y el
    # maestro los guarda por gramo, así que el precio del kilo se divide por
    # 1000. Sin estas claves el DTE entraría como gasto "insumos varios" y la
    # receta seguiría costeando con el precio de la cotización.
    "lupulo chinook":         ("Lupulo Chinook",                      1000),
    "lupulo centennial":      ("Lupulo Centennial",                   1000),
    "lupulo amarillo":        ("Lupulo Amarillo",                     1000),

    # ── MACC SPA ──────────────────────────────────────────────────────────────
    "pale ale patagonia malt 25":              ("Malta Pale Ale",        25),
    "munich patagonia malt 25":                ("Malta Munich",          25),
    "chocolate malt - crisp":                  ("Malta Chocolate",        1),
    "carafa especial tipo 2 weyermann 10 kilo":("Malta Carafa 2",        10),
    "carafa especial tipo 2 weyermann 1 kilo": ("Malta Carafa 2",         1),
    "roast barley":                            ("Cebada Tostada",         1),
    "roasted barley":                          ("Cebada Tostada",         1),  # la marca da igual
    "cara 50 ebc":                             ("Malta Cara 50 / Ruby", 10),  # saco Castle Malting
    "avena 10 kilos":                          ("Avena",                 10),
    "avena 1 kilo":                            ("Avena",                  1),
    "hojuelas de cebada 10":                   ("Hojuela de Cebada",     10),
    "hojuelas de cebada 1 kilo":               ("Hojuela de Cebada",      1),
    "lupulo hallertau magnum 500":             ("Lupulo Magnum",         500),
    "lupulo el dorado 1 kilo":                 ("Lupulo El Dorado",     1000),
    "lupulo citra 1 kilo":                     ("Lupulo Citra",         1000),
    "cola de pescado 100":                     ("Cola de Pescado",       100),
    "cola de pescado 50":                      ("Cola de Pescado",        50),

    # ── Gourmet Select ────────────────────────────────────────────────────────
    "grue de cacao":          ("Cacao",                                   1),
    "pasta de pistacho":      ("Pistacho",                                1),   # pote de 1 kg

    # ── Clean Ice SA ──────────────────────────────────────────────────────────
    "co2 anhidrido":          ("CO2",                                     1),

    # ── Lúdico (café en grano de la Stout Café/Cacao) ─────────────────────────
    # Claves sin tilde a propósito: el NmbItem llega como "Café grano ..." y el
    # match es por substring, así no depende de cómo venga escrito el acento.
    # El formato de 500 g divide por 0,5 para dejar siempre el precio por kilo.
    "grano bolivia 1kg":      ("Café",                                    1),
    "grano bolivia 500g":     ("Café",                                  0.5),

    # ── Limpieza (Mundo Cervecero y Almacén Cervecero) ────────────────────────
    "base peracetico":        ("Desinfectante Peracetico",                 1),   # precio por litro
    "desinfectante 5 kg":     ("Desinfectante Peracetico",                 5),   # bidón de 5 litros
    "acido fosforico 250ml":  ("Fosfórico",                              250),   # frasco 250 ml
    "acido fosforico":        ("Fosfórico",                             1000),   # botella de 1 litro
    "detergente alcalino 5":  ("Detergente Alcalino",                      5),   # bidón 5 kg
    "detergente alcalino 6":  ("Detergente Alcalino",                      6),   # bidón 6 kg
    "detergente alcalino 23": ("Detergente Alcalino",                     23),   # bidón 23 kg

    # ── Envasado — botellas (sacos de 70 u 80 unidades) ──────────────────────
    "saco  70 botella baviera":         ("Botella 330ml Baviera",          70),  # Mundo Cervecero
    "saco 70 botella baviera":          ("Botella 330ml Baviera",          70),
    "saco 70 botellas genericas":       ("Botella 330ml",                  70),  # Mundo Cervecero
    "botellas 330cc generica saco 80":  ("Botella 330ml",                  80),  # Almacén Cervecero
    "botellas 330cc baviera saco 80":   ("Botella 330ml Baviera",          80),  # Almacén Cervecero

    # ── Envasado — tapas ──────────────────────────────────────────────────────
    "tapa corona":            ("Tapa Corona",                               1),  # precio por unidad
    "tapa protectora barril": ("Tapa Barril",                               1),  # precio por unidad

    # ── Envasado — cajas ──────────────────────────────────────────────────────
    "caja sola para 12 botellas": ("Caja 12 botellas",                      1),
    "caja sola / botella 330cc":  ("Caja 24 botellas",                      1),

    # ── Envasado — barriles PET ───────────────────────────────────────────────
    "petainer keg 30l":           ("Barril PET 30L",   1),   # Petainer Chile
    "barril plastico one way 30l": ("Barril PET 30L",  1),   # MACC SPA

    # ── Envasado — cajas MACC ─────────────────────────────────────────────────
    "caja sin separadores para 24": ("Caja 24 botellas", 1),

    # ── Clarificantes adicionales ─────────────────────────────────────────────
    "super f 500 ml":         ("Clarificante Super F", 500),  # 500ml → precio/ml

    # ── Limpieza adicional ────────────────────────────────────────────────────
    "desincrustante concentrado": ("Desincrustante",   1),    # precio por litro
}


def _load_procesados():
    if LOG_PROCESADOS.exists():
        with open(LOG_PROCESADOS, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def _save_procesados(procesados):
    with open(LOG_PROCESADOS, "w", encoding="utf-8") as f:
        json.dump(sorted(procesados), f, indent=2, ensure_ascii=False)


def _parsear_documento(doc):
    """Extrae datos de un elemento <Documento> ET. Retorna dict o None si inválido."""
    enc = doc.find("Encabezado")
    if enc is None:
        return None
    id_doc  = enc.find("IdDoc")
    emisor  = enc.find("Emisor")
    totales = enc.find("Totales")
    if id_doc is None or emisor is None or totales is None:
        return None

    monto_neto  = int(float(totales.findtext("MntNeto")  or 0))
    monto_total = int(float(totales.findtext("MntTotal") or 0))

    items = []
    for det in doc.findall("Detalle"):
        nombre = (det.findtext("NmbItem") or "").strip()
        qty    = float(det.findtext("QtyItem")    or 1)
        precio = float(det.findtext("PrcItem")    or 0)
        monto  = int(float(det.findtext("MontoItem") or 0))
        items.append({"nombre": nombre, "qty": qty, "precio_unitario": precio, "monto": monto})

    return {
        "tipo_dte":    id_doc.findtext("TipoDTE"),
        "folio":       id_doc.findtext("Folio"),
        "fecha":       id_doc.findtext("FchEmis"),
        "rut_emisor":  (emisor.findtext("RUTEmisor") or "").strip(),
        "razon_social": (emisor.findtext("RznSoc")   or "").strip(),
        "monto_neto":  monto_neto,
        "monto_total": monto_total,
        "items":       items,
    }


def parse_contenido(raw, nombre="(sin nombre)"):
    """Parsea los bytes de un DTE XML (ISO-8859-1). Retorna lista de dicts.

    Función pura (no lee disco): la comparten la CLI y el importador del
    dashboard. Un archivo puede traer varios <Documento> (descarga masiva SII).
    """
    content = raw.replace(b'encoding="ISO-8859-1"', b'encoding="UTF-8"')
    content = content.replace(b"encoding='ISO-8859-1'", b"encoding='UTF-8'")
    content_str = content.decode("iso-8859-1")
    content_clean = re.sub(r' xmlns="[^"]+"', "", content_str)

    root = ET.fromstring(content_clean.encode("utf-8"))
    documentos = root.findall(".//Documento")
    if not documentos:
        raise ValueError(f"No se encontró <Documento> en {nombre}")

    dtes = []
    for doc in documentos:
        datos = _parsear_documento(doc)
        # La guía de despacho acompaña la mercadería; la compra la registra la
        # factura que llega después. Procesar las dos duplicaba el gasto.
        if datos and datos["tipo_dte"] not in TIPOS_NO_COMPRA:
            dtes.append(datos)
    return dtes


def parse_xml(filepath):
    """Parsea DTE XML (ISO-8859-1). Retorna lista de dicts — uno por documento."""
    with open(filepath, "rb") as f:
        raw = f.read()
    return parse_contenido(raw, filepath.name)


def procesar_insumos(dte, cur):
    """Actualiza precios en maestro_insumos según los items del DTE.

    El precio solo se pisa si esta factura es igual o más nueva que la que fijó
    el precio vigente (`precio_fecha_dte`). Sin esa guarda manda el último
    archivo procesado y no la factura más reciente: reimportar una compra vieja
    dejaría el insumo con un precio de hace meses, en silencio.

    Retorna (actualizados, no_mapeados, omitidos), listas de texto para mostrar.
    """
    actualizados, no_mapeados, omitidos = [], [], []
    fecha = dte["fecha"]
    for item in dte["items"]:
        nombre_lower = item["nombre"].lower()
        match = next(
            ((k, v) for k, v in ITEM_MAP.items() if k in nombre_lower), None
        )
        if not match:
            no_mapeados.append(item["nombre"])
            continue
        _, (nombre_bd, unidades_paquete) = match
        precio_por_unidad = round(item["precio_unitario"] / unidades_paquete, 4)
        cur.execute(
            # actualizado_el va en el mismo UPDATE: sin eso la columna marcaría
            # la última edición manual aunque el precio lo cambiara una factura.
            """UPDATE maestro_insumos
               SET precio_neto_unitario = %s, actualizado_el = NOW(), precio_fecha_dte = %s
               WHERE nombre = %s
                 AND (precio_fecha_dte IS NULL OR precio_fecha_dte <= %s)""",
            (precio_por_unidad, fecha, nombre_bd, fecha)
        )
        if cur.rowcount:
            actualizados.append(f"{nombre_bd} -> ${precio_por_unidad:.4f}/unidad")
            continue

        # Sin filas tocadas hay dos causas distintas y conviene no confundirlas:
        # el insumo no existe (ITEM_MAP apunta a un nombre que no está en el
        # maestro) o el precio vigente viene de una factura más nueva.
        cur.execute(
            "SELECT precio_fecha_dte FROM maestro_insumos WHERE nombre = %s", (nombre_bd,))
        fila = cur.fetchone()
        if fila is None:
            no_mapeados.append(f"{item['nombre']} (no existe el insumo '{nombre_bd}')")
        else:
            omitidos.append(
                f"{nombre_bd}: el precio vigente es de una factura más nueva "
                f"({fila[0]}), esta es del {fecha}")
    return actualizados, no_mapeados, omitidos


# Categoría de las líneas que factura un proveedor de insumos y no son insumo
# de receta (servicios de molienda, fittings, ferretería).
CATEGORIA_NO_INSUMO = "insumos varios"
LARGO_MAX_DESCRIPCION = 300


def procesar_lineas_no_insumo(dte, no_mapeados, cur):
    """Registra como gasto lo que un proveedor de insumos factura y no es insumo.

    Sin esto esas líneas quedaban en el aire: no actualizan ningún precio porque
    no corresponden a un insumo del maestro, y la factura tampoco entra a
    gastos_operativos porque su emisor está en PROVEEDORES_INSUMOS. Plata
    gastada que no aparecía en ninguna parte.

    Va una sola fila por factura —gastos_operativos es único por
    (folio, rut_emisor)— con los ítems listados en la descripción. El monto es
    el de esas líneas, no el de la factura completa; el total se prorratea
    sobre el neto para no inventar impuestos.

    Retorna True si insertó la fila.
    """
    sueltos = [i for i in dte["items"] if i["nombre"] in set(no_mapeados)]
    neto = sum(i["monto"] for i in sueltos)
    if not sueltos or neto <= 0:
        return False

    neto_factura = dte["monto_neto"] or 0
    total = round(dte["monto_total"] * neto / neto_factura) if neto_factura > 0 else neto
    descripcion = ", ".join(i["nombre"] for i in sueltos)[:LARGO_MAX_DESCRIPCION]

    cur.execute(
        """
        INSERT INTO gastos_operativos
            (folio, tipo_documento, fecha_emision, rut_emisor,
             razon_social_emisor, descripcion, monto_neto, monto_total, categoria)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (folio, rut_emisor) DO NOTHING
        """,
        (dte["folio"], dte["tipo_dte"], dte["fecha"], dte["rut_emisor"],
         dte["razon_social"], descripcion, neto, total, CATEGORIA_NO_INSUMO)
    )
    return cur.rowcount > 0


def procesar_gasto(dte, categoria, cur):
    """Inserta el DTE como gasto operativo. Retorna True si fue insertado."""
    descripcion = dte["items"][0]["nombre"] if dte["items"] else dte["razon_social"]
    cur.execute(
        """
        INSERT INTO gastos_operativos
            (folio, tipo_documento, fecha_emision, rut_emisor,
             razon_social_emisor, descripcion, monto_neto, monto_total, categoria)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (folio, rut_emisor) DO NOTHING
        """,
        (dte["folio"], dte["tipo_dte"], dte["fecha"], dte["rut_emisor"],
         dte["razon_social"], descripcion,
         dte["monto_neto"], dte["monto_total"], categoria)
    )
    return cur.rowcount > 0


def main():
    xmls = sorted(CARPETA.glob("*.xml"))
    if not xmls:
        print(f"No hay XMLs en {CARPETA}/")
        return

    procesados = _load_procesados()
    pendientes = [x for x in xmls if x.name not in procesados]

    print(f"XMLs en carpeta: {len(xmls)} | Procesados: {len(procesados)} | Pendientes: {len(pendientes)}")

    if not pendientes:
        print("Todo al día — nada nuevo que procesar.")
        return

    try:
        conn = psycopg2.connect(**DB_CONFIG)
    except psycopg2.OperationalError as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    nuevos_procesados = set()
    try:
        for xml_path in pendientes:
            print(f"\n-> {xml_path.name}")
            try:
                dtes = parse_xml(xml_path)
            except Exception as e:
                print(f"  ERROR al parsear: {e}")
                continue

            # Un archivo puede tener múltiples documentos (descarga masiva SII)
            if len(dtes) > 1:
                print(f"  [{len(dtes)} documentos en este archivo]")

            archivo_con_error = False
            for dte in dtes:
                rut = dte["rut_emisor"]
                print(f"  Folio {dte['folio']} | {dte['razon_social']} ({rut}) | ${dte['monto_total']:,}")

                with conn:
                    cur = conn.cursor()
                    if rut in PROVEEDORES_GASTOS:
                        _, categoria = PROVEEDORES_GASTOS[rut]
                        insertado = procesar_gasto(dte, categoria, cur)
                        estado = "insertado" if insertado else "ya existía"
                        print(f"    Gasto [{categoria}]: {estado}")
                    elif rut in PROVEEDORES_INSUMOS:
                        actualizados, no_mapeados, omitidos = procesar_insumos(dte, cur)
                        for msg in actualizados:
                            print(f"    Precio: {msg}")
                        for msg in omitidos:
                            print(f"    Sin cambio: {msg}")
                        if procesar_lineas_no_insumo(dte, no_mapeados, cur):
                            print(f"    Gasto [{CATEGORIA_NO_INSUMO}]: {', '.join(no_mapeados)}")
                        elif no_mapeados:
                            print(f"    Sin mapeo (omitido): {', '.join(no_mapeados)}")
                        if not actualizados and not no_mapeados:
                            print(f"    Sin ítems reconocidos para {PROVEEDORES_INSUMOS[rut]}")
                    else:
                        print(f"    AVISO: RUT {rut} sin clasificar — omitido")
                        print(f"    Para procesar: agregar a PROVEEDORES_INSUMOS o PROVEEDORES_GASTOS")
                        archivo_con_error = True

            if not archivo_con_error:
                nuevos_procesados.add(xml_path.name)

        _save_procesados(procesados | nuevos_procesados)
        print(f"\nSync completo. Procesados nuevos: {len(nuevos_procesados)}")
        if nuevos_procesados:
            print("Verifica costos con: python scripts/costo_sku.py")

    except psycopg2.Error as e:
        print(f"ERROR DB: {e}")
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
