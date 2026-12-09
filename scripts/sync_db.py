#!/usr/bin/env python3
"""
sync_db.py - Zigurat ERP
Inserta en PostgreSQL los datos del changes.json validado.
SIEMPRE ejecutar validate_changes.py antes de este script.

Uso:
    python sync_db.py changes.json

Flujo completo:
    1. python parse_dte.py archivo.xml
    2. python validate_changes.py changes.json
    3. python sync_db.py changes.json        ← este script
"""

import hashlib
import json
import os
import sys
from pathlib import Path
from datetime import datetime

try:
    from _console import force_utf8          # ejecutado como script
    from _wiki import actualizar_fichas
    import archivo_dte
except ImportError:
    from scripts._console import force_utf8  # importado como paquete (tests)
    from scripts._wiki import actualizar_fichas
    from scripts import archivo_dte

force_utf8()

try:
    import psycopg2
    from psycopg2.extras import execute_values
except ImportError:
    print("ERROR: Falta la librería psycopg2.")
    print("Instala con: pip install psycopg2-binary")
    sys.exit(1)


# ─── Carga de variables de entorno desde .env ─────────────────────────────────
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


# ─── Configuración de conexión ────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.environ.get("DB_HOST", "localhost"),
    "port":     int(os.environ.get("DB_PORT", 5432)),
    "dbname":   os.environ.get("DB_NAME", "dte_facturas_chile"),
    "user":     os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", ""),
}


# ─── Verificación del flag de validación ──────────────────────────────────────

def flag_valido(ruta_changes, flag_path):
    """True solo si el flag existe y su hash coincide con el changes.json actual.

    validate_changes.py guarda el SHA-256 del archivo validado; si changes.json
    se regeneró después (otro parse_dte.py sin re-validar), el hash no coincide
    y hay que bloquear el sync. Un flag con formato antiguo ('ok') tampoco vale.
    """
    flag = Path(flag_path)
    if not flag.exists():
        return False
    esperado = flag.read_text(encoding="utf-8").strip()
    actual = hashlib.sha256(Path(ruta_changes).read_bytes()).hexdigest()
    return esperado == actual


# ─── Conexión ─────────────────────────────────────────────────────────────────

def conectar():
    """Establece conexión a PostgreSQL."""
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        return conn
    except psycopg2.OperationalError as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL:")
        print(f"  {e}")
        print()
        print("Verifica que PostgreSQL esté corriendo y que los datos de")
        print("conexión en sync_db.py sean correctos.")
        sys.exit(1)


# ─── Verificar duplicados ─────────────────────────────────────────────────────

def obtener_folios_existentes(cur, folios_a_verificar):
    """
    Consulta PostgreSQL para ver qué folios ya existen en la tabla ventas.
    Retorna un set de tuplas (folio, tipo_documento).
    """
    if not folios_a_verificar:
        return set()

    placeholders = ",".join(["(%s,%s)"] * len(folios_a_verificar))
    valores = [v for par in folios_a_verificar for v in par]

    cur.execute(f"""
        SELECT folio, tipo_documento
        FROM ventas
        WHERE (folio::integer, tipo_documento::text) IN ({placeholders})
    """, valores)

    return {(row[0], str(row[1])) for row in cur.fetchall()}


# ─── Insertar cliente ─────────────────────────────────────────────────────────

def upsert_cliente(cur, cliente):
    """
    Inserta o actualiza un cliente.
    Si el RUT ya existe, actualiza razon_social, direccion y comuna.
    """
    cur.execute("""
        INSERT INTO clientes (rut_cliente, razon_social, direccion, comuna)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (rut_cliente)
        DO UPDATE SET
            razon_social = EXCLUDED.razon_social,
            direccion    = EXCLUDED.direccion,
            comuna       = EXCLUDED.comuna,
            updated_at   = NOW()
    """, (
        cliente["rut_cliente"],
        cliente["razon_social"],
        cliente.get("direccion"),
        cliente.get("comuna"),
    ))


# ─── Migración: columnas de ajuste por NC ────────────────────────────────────

def ensure_columnas_ajuste(cur):
    """
    Agrega monto_neto_ajustado y monto_total_ajustado a ventas si no existen.
    Estas columnas reflejan el neto real de la factura después de aplicar NC.
    """
    cur.execute("""
        ALTER TABLE ventas
            ADD COLUMN IF NOT EXISTS monto_neto_ajustado  numeric,
            ADD COLUMN IF NOT EXISTS monto_total_ajustado numeric
    """)


# ─── Aplicar Nota de Crédito sobre factura referenciada ──────────────────────

def aplicar_nota_credito(cur, venta):
    """
    Cuando se inserta una NC (tipo 61), descuenta su monto de la factura
    original referenciada actualizando monto_neto_ajustado / monto_total_ajustado.
    Si ya existe un ajuste previo (otra NC sobre la misma factura), acumula.
    Si la NC deja la factura en $0 (anulación total), cierra la factura
    asignando fecha_pago = fecha de la NC para que no aparezca como pendiente.
    """
    folio_ref = venta.get("folio_referencia")
    tipo_ref  = venta.get("tipo_documento_referencia")
    if not folio_ref or not tipo_ref:
        return False

    # Los montos de la NC ya son negativos; usamos abs() para restar
    cur.execute("""
        UPDATE ventas
        SET
            monto_neto_ajustado  = COALESCE(monto_neto_ajustado,  monto_neto)  + %s,
            monto_total_ajustado = COALESCE(monto_total_ajustado, monto_total) + %s
        WHERE folio           = %s
          AND tipo_documento  = %s
    """, (
        venta["monto_neto"],    # ya negativo → suma un negativo = resta
        venta["monto_total"],   # ídem
        folio_ref,
        tipo_ref,
    ))

    # Si la NC anuló completamente la factura (monto_total_ajustado <= 0),
    # marcarla como cerrada con la fecha de la NC para excluirla de cobros pendientes
    cur.execute("""
        UPDATE ventas
        SET fecha_pago = %s
        WHERE folio          = %s
          AND tipo_documento = %s
          AND COALESCE(monto_total_ajustado, monto_total) <= 0
          AND fecha_pago IS NULL
    """, (venta["fecha"], folio_ref, tipo_ref))

    return cur.rowcount > 0


# ─── Aplicar NCs pendientes sobre factura recién insertada ───────────────────

def aplicar_nc_pendientes(cur, venta):
    """
    Al insertar una factura, verifica si ya existen NCs en la BD
    que la referencien. Si las hay, aplica el ajuste retroactivo.
    Esto resuelve el caso donde la NC se sincronizó antes que la factura.
    Si el ajuste deja la factura en $0, la cierra con la fecha de la NC más reciente.
    Retorna la cantidad de NCs aplicadas.
    """
    folio = venta["folio"]
    tipo = venta["tipo_documento"]

    # Buscar NCs que referencien esta factura (incluyendo fecha para el cierre)
    cur.execute("""
        SELECT monto_neto, monto_total, fecha
        FROM ventas
        WHERE tipo_documento = 61
          AND folio_referencia = %s
          AND tipo_documento_referencia = %s
        ORDER BY fecha DESC
    """, (folio, tipo))

    ncs = cur.fetchall()
    if not ncs:
        return 0

    # Sumar todos los montos de NC (ya son negativos desde parse_dte.py)
    total_neto  = sum(nc[0] for nc in ncs)
    total_monto = sum(nc[1] for nc in ncs)
    fecha_nc_reciente = ncs[0][2]  # la NC más reciente para el cierre

    # Aplicar ajuste: monto original + sum(NCs negativas)
    cur.execute("""
        UPDATE ventas
        SET monto_neto_ajustado  = monto_neto  + %s,
            monto_total_ajustado = monto_total + %s
        WHERE folio          = %s
          AND tipo_documento = %s
    """, (total_neto, total_monto, folio, tipo))

    # Si la(s) NC(s) anularon completamente la factura, cerrarla
    cur.execute("""
        UPDATE ventas
        SET fecha_pago = %s
        WHERE folio          = %s
          AND tipo_documento = %s
          AND COALESCE(monto_total_ajustado, monto_total) <= 0
          AND fecha_pago IS NULL
    """, (fecha_nc_reciente, folio, tipo))

    return len(ncs)


# ─── Insertar venta ───────────────────────────────────────────────────────────

def insertar_venta(cur, venta):
    """
    Inserta una venta en la tabla ventas.
    razon_social_receptor se inyecta desde cliente.razon_social en el loop principal.
    """
    cur.execute("""
        INSERT INTO ventas (
            folio,
            tipo_documento,
            fecha,
            rut_cliente,
            razon_social_receptor,
            monto_neto,
            iva,
            impuesto_adicional,
            monto_total,
            folio_referencia,
            tipo_documento_referencia,
            razon_referencia
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        venta["folio"],
        venta["tipo_documento"],
        venta["fecha"],
        venta["rut_cliente"],
        venta.get("razon_social_receptor"),   # viene de cliente.razon_social
        venta["monto_neto"],
        venta["iva"],
        venta.get("impuesto_adicional", 0),
        venta["monto_total"],
        venta.get("folio_referencia"),
        venta.get("tipo_documento_referencia"),
        venta.get("razon_referencia"),
    ))


# ─── Insertar productos ───────────────────────────────────────────────────────

def insertar_productos(cur, folio, tipo_documento, productos):
    """
    Inserta las líneas de productos asociadas a un folio.
    """
    if not productos:
        return

    rows = [
        (
            folio,
            tipo_documento,
            prod["nombre_producto"],
            prod["cantidad"],
            prod["precio_unitario"],
            prod["total_linea"],
        )
        for prod in productos
    ]

    execute_values(cur, """
        INSERT INTO productos (
            folio,
            tipo_documento,
            nombre_producto,
            cantidad,
            precio_unitario,
            total_linea
        ) VALUES %s
    """, rows)


# ─── Insertar evidencia del DTE ───────────────────────────────────────────────
# Las tablas dte_* guardan el documento tal como lo emitió el SII, sin filtrar ni
# normalizar signos. Se escriben una vez y nadie las corrige después: los
# cálculos derivados viven en otro lado y se recalculan de cero.
#
# Existen porque el pipeline venía descartando la línea "Logistica" (media mitad
# del precio del barril), los descuentos globales, el código de impuesto por
# línea y la tasa. Ver scripts/migrate_evidencia_dte.py.

def insertar_lineas_dte(cur, folio, tipo_documento, lineas):
    """Guarda TODAS las líneas del detalle, incluida la logística."""
    if not lineas:
        return

    rows = [
        (
            tipo_documento,
            folio,
            linea.get("nro_linea"),
            linea.get("nombre_producto"),
            linea.get("descripcion"),
            linea.get("cantidad"),
            linea.get("precio_unitario"),
            linea.get("total_linea"),
            linea.get("cod_imp_adic"),
        )
        for linea in lineas
    ]

    execute_values(cur, """
        INSERT INTO dte_lineas (
            tipo_documento,
            folio,
            nro_linea,
            nombre_producto,
            descripcion,
            cantidad,
            precio_unitario,
            total_linea,
            cod_imp_adic
        ) VALUES %s
    """, rows)


def insertar_ajustes_globales(cur, folio, tipo_documento, ajustes):
    """Guarda los <DscRcgGlobal>: sin ellos, el monto de una línea se confunde
    con su neto."""
    if not ajustes:
        return

    rows = [
        (
            tipo_documento,
            folio,
            ajuste.get("nro_linea"),
            ajuste.get("tipo_movimiento"),
            ajuste.get("glosa"),
            ajuste.get("tipo_valor"),
            ajuste.get("valor"),
            ajuste.get("indicador_exento"),
        )
        for ajuste in ajustes
    ]

    execute_values(cur, """
        INSERT INTO dte_ajustes_globales (
            tipo_documento,
            folio,
            nro_linea,
            tipo_movimiento,
            glosa,
            tipo_valor,
            valor,
            indicador_exento
        ) VALUES %s
    """, rows)


def insertar_impuestos_dte(cur, folio, tipo_documento, impuestos):
    """Guarda todos los <ImptoReten> con su tipo y su tasa, no solo el primer
    monto como hace `ventas.impuesto_adicional`."""
    if not impuestos:
        return

    rows = [
        (
            tipo_documento,
            folio,
            impuesto.get("tipo"),
            impuesto.get("tasa"),
            impuesto.get("monto"),
        )
        for impuesto in impuestos
    ]

    execute_values(cur, """
        INSERT INTO dte_impuestos (
            tipo_documento,
            folio,
            tipo,
            tasa,
            monto
        ) VALUES %s
    """, rows)


def registrar_archivo_dte(cur, folio, tipo_documento, archivo):
    """Deja constancia del XML del que salió este documento.

    Un XML trae varios documentos, así que el hash y la ruta se repiten: una
    fila por documento. Sin esto no hay forma de volver a auditar un DTE, que es
    justo lo que dejó el histórico irrecuperable.
    """
    if not archivo:
        return

    execute_values(cur, """
        INSERT INTO dte_archivos (
            tipo_documento,
            folio,
            hash_sha256,
            archivo_origen,
            ruta_archivo
        ) VALUES %s
        ON CONFLICT (tipo_documento, folio) DO NOTHING
    """, [(
        tipo_documento,
        folio,
        archivo.get("hash_sha256"),
        archivo.get("nombre"),
        archivo.get("ruta"),
    )])


# ─── Lógica principal ─────────────────────────────────────────────────────────

def sincronizar_en_cursor(cur, documentos, archivo=None):
    """
    Inserta los documentos usando un cursor ya abierto dentro de una transacción.

    `archivo` es opcional: {"nombre", "hash_sha256", "ruta"} del XML de origen,
    para dejar registro de dónde salió cada documento. El importador del
    dashboard puede no tenerlo; la evidencia del detalle no depende de él.

    Es el núcleo del sync: lo comparten la CLI (`sincronizar`) y el importador
    del dashboard (`app/negocio/importador.py`), para que las reglas de negocio
    —omitir folios duplicados, aplicar notas de crédito en ambos sentidos,
    upsert de clientes— vivan en un solo lugar.

    No abre conexión, no imprime y no maneja la transacción: eso es del llamador.
    Retorna un dict con el resumen y `detalle` (las líneas que imprime la CLI).
    """
    resultado = {
        "insertados": 0,
        "productos": 0,
        "duplicados": [],   # [{"folio": .., "tipo": ..}]
        "ruts": [],         # RUTs de clientes tocados (para actualizar la wiki)
        "detalle": [],
    }

    folios_a_verificar = [
        (doc["venta"]["folio"], doc["venta"]["tipo_documento"])
        for doc in documentos
    ]

    # ── 0. Migración: asegurar columnas de ajuste ─────────────────────────────
    ensure_columnas_ajuste(cur)

    # ── 1. Verificar duplicados en BD ─────────────────────────────────────────
    resultado["detalle"].append("  Verificando folios existentes en BD...")
    existentes = obtener_folios_existentes(cur, folios_a_verificar)

    duplicados = [
        (folio, tipo)
        for folio, tipo in folios_a_verificar
        if (folio, tipo) in existentes
    ]
    resultado["duplicados"] = [{"folio": f, "tipo": str(t)} for f, t in duplicados]

    if duplicados:
        resultado["detalle"].append("")
        resultado["detalle"].append(f"  ⚠️  Folios ya existentes en BD ({len(duplicados)}):")
        for folio, tipo in duplicados:
            resultado["detalle"].append(f"     Folio {folio} tipo {tipo} → se omitirá")
        resultado["detalle"].append("")

    # ── 2. Filtrar solo documentos nuevos ─────────────────────────────────────
    docs_nuevos = [
        doc for doc in documentos
        if (doc["venta"]["folio"], doc["venta"]["tipo_documento"]) not in existentes
    ]

    if not docs_nuevos:
        resultado["detalle"].append("  ℹ️  Todos los folios ya existen en la BD.")
        resultado["detalle"].append("  No hay nada nuevo que insertar.")
        return resultado

    resultado["detalle"].append(f"  Documentos a insertar: {len(docs_nuevos)}")
    resultado["detalle"].append("")

    # ── 3. Insertar cada documento ────────────────────────────────────────────
    for doc in docs_nuevos:
        venta     = doc["venta"]
        cliente   = doc["cliente"]
        productos = doc["productos"]

        folio = venta["folio"]

        # Inyectar razon_social_receptor desde el objeto cliente
        venta["razon_social_receptor"] = cliente.get("razon_social")

        # Upsert cliente (puede que ya exista)
        upsert_cliente(cur, cliente)

        # Insertar venta
        insertar_venta(cur, venta)

        # Insertar líneas de productos
        insertar_productos(cur, folio, venta["tipo_documento"], productos)

        # Evidencia completa del DTE (tablas dte_*): todo lo que trae el XML,
        # incluida la logística que `productos` descarta a propósito.
        tipo = venta["tipo_documento"]
        insertar_lineas_dte(cur, folio, tipo, doc.get("lineas", []))
        insertar_ajustes_globales(cur, folio, tipo, doc.get("ajustes_globales", []))
        insertar_impuestos_dte(cur, folio, tipo, doc.get("impuestos", []))
        registrar_archivo_dte(cur, folio, tipo, archivo)

        # Si es Nota de Crédito, descontar de la factura referenciada
        if str(venta["tipo_documento"]) == "61":
            ajustada = aplicar_nota_credito(cur, venta)
            ref_info = f" → descuenta folio {venta.get('folio_referencia')}"
            if not ajustada:
                ref_info += " (factura ref. no encontrada en BD)"
        else:
            # Buscar NCs pendientes que referencien esta factura
            nc_count = aplicar_nc_pendientes(cur, venta)
            ref_info = f" → {nc_count} NC pendiente(s) aplicada(s)" if nc_count > 0 else ""

        resultado["insertados"] += 1
        resultado["productos"] += len(productos)
        rut = cliente.get("rut_cliente")
        if rut and rut not in resultado["ruts"]:
            resultado["ruts"].append(rut)

        resultado["detalle"].append(
            f"  ✓ Folio {folio} | "
            f"{cliente['razon_social']} | "
            f"${venta['monto_total']:,} | "
            f"{len(productos)} producto(s){ref_info}"
        )

    return resultado


def sincronizar(changes):
    """
    Sincroniza los documentos del changes.json con PostgreSQL.
    Usa una transacción: si algo falla, revierte todo.
    """
    documentos = changes["documentos"]

    # Archivar el XML original antes de escribir. Si la transacción revierte,
    # sobra un archivo (inofensivo); al revés quedarían filas apuntando a nada.
    ruta_origen = changes.get("metadata", {}).get("ruta_origen")
    archivo = archivo_dte.archivar(ruta_origen) if ruta_origen else None
    if archivo:
        print(f"✓ XML archivado: {archivo['ruta']}")
    elif ruta_origen:
        print(f"⚠️  No se pudo archivar el XML de origen: {ruta_origen}")

    conn = conectar()
    print(f"✓ Conectado a PostgreSQL: {DB_CONFIG['dbname']}")
    print()

    try:
        with conn:  # transacción automática
            cur = conn.cursor()
            res = sincronizar_en_cursor(cur, documentos, archivo=archivo)

        # Se imprime tras cerrar la transacción: si algo falló, no se reporta
        # como hecho un insert que terminó en rollback.
        for linea in res["detalle"]:
            print(linea)

        return (res["insertados"], res["productos"],
                len(res["duplicados"]), res["ruts"])

    except psycopg2.Error as e:
        print()
        print(f"ERROR en PostgreSQL: {e}")
        print("Se revirtió toda la transacción. No se insertó nada.")
        sys.exit(1)
    finally:
        conn.close()


def main():
    if len(sys.argv) < 2:
        print("Uso: python sync_db.py changes.json")
        sys.exit(1)

    ruta = Path(sys.argv[1])
    if not ruta.exists():
        print(f"ERROR: No se encontró el archivo: {ruta}")
        sys.exit(1)

    print("=" * 60)
    print("ZIGURAT ERP — Sincronización a PostgreSQL")
    print("=" * 60)
    print()

    with open(ruta, "r", encoding="utf-8") as f:
        changes = json.load(f)

    # ── Verificar que validate_changes.py fue ejecutado primero ───────────────
    # El flag guarda el hash del changes.json validado: bloquea tanto la falta
    # de validación como un changes.json regenerado después de validarse.
    validated_flag = Path(".changes_validated")
    if not flag_valido(ruta, validated_flag):
        print("=" * 60)
        if validated_flag.exists():
            print("❌ BLOQUEADO: changes.json cambió después de validarse")
            print("   (o el flag es de una versión anterior).")
        else:
            print("❌ BLOQUEADO: changes.json no ha sido validado.")
        print("   Ejecuta validate_changes.py primero:")
        print("   python scripts/validate_changes.py changes.json")
        print("=" * 60)
        sys.exit(1)

    meta = changes.get("metadata", {})
    resumen = changes.get("resumen_financiero", {})

    print(f"  Archivo:       {meta.get('archivo_origen', '?')}")
    print(f"  Documentos:    {meta.get('total_documentos', '?')}")
    print(f"  Monto total:   ${resumen.get('total_monto_total', 0):,}")
    print()

    inicio = datetime.now()
    insertados, productos_insertados, duplicados, ruts = sincronizar(changes)
    fin = datetime.now()
    duracion = (fin - inicio).total_seconds()

    print()
    print("=" * 60)
    print("RESULTADO")
    print("=" * 60)
    print(f"  ✓ Facturas insertadas:   {insertados}")
    print(f"  ✓ Productos insertados:  {productos_insertados}")
    if duplicados:
        print(f"  ⚠  Folios omitidos (ya existían): {duplicados}")
    print(f"  ⏱  Tiempo: {duracion:.2f} segundos")
    print()

    if insertados > 0:
        print("✅ Sincronización completada exitosamente")
    else:
        print("ℹ️  No se insertó nada (todo ya existía en la BD)")
    print("=" * 60)

    # Limpiar flag de validación
    if validated_flag.exists():
        validated_flag.unlink()

    if insertados > 0:
        recalcular_atribucion()
        actualizar_fichas(ruts, origen="sync_db")


def recalcular_atribucion():
    """Pone al día el dinero por cerveza tras importar por consola.

    Hasta el 2026-11-29 solo el botón del dashboard lo hacía, y 90 facturas
    importadas por esta vía quedaron fuera del ranking de cervezas por 3 meses.
    No es fatal: las facturas ya quedaron guardadas, y el sync diario a la nube
    vuelve a intentarlo antes de publicar.
    """
    import subprocess
    script = Path(__file__).resolve().parent / "calcular_atribucion.py"
    print("\n→ Recalculando dinero por cerveza (calcular_atribucion.py)...")
    try:
        proc = subprocess.run([sys.executable, str(script)], capture_output=True,
                              text=True, timeout=300, encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f"⚠  No se pudo recalcular la atribución: {e}")
        return
    salida = (proc.stdout or proc.stderr or "").strip().splitlines()
    marca = "✅" if proc.returncode == 0 else "⚠ "
    print(f"{marca} {salida[-1] if salida else 'sin salida'}")


if __name__ == "__main__":
    main()
