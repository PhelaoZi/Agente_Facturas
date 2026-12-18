#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_nube.py - Zigurat ERP
Replica de SOLO LECTURA del Postgres local hacia el proyecto InsForge
(zigurat-movil). La BD local sigue siendo la fuente de verdad.

Flujo: leer 6 tablas locales + la vista de costos -> TRUNCATE + INSERT
masivo en la nube dentro de UNA transaccion -> registrar metadatos
(ultimo_sync, saldo_banco) en sync_meta. Las migraciones idempotentes
(views canonicas, tabla costo_sku, tablas de chat/tareas) se aplican en
CADA corrida (autoreparables); --init ademas crea las tablas base
(esquema copiado de la BD local con pg_dump --schema-only).

NO FATAL: siempre termina con exit code (0 ok, 1 error) y loggea; quien lo
invoque desde el pipeline debe tratar el 1 como warning, nunca abortar.

Uso:
    python scripts/sync_nube.py           # replica los datos
    python scripts/sync_nube.py --init    # primera vez: esquema + views + datos
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from app.negocio.flujo import SQL_SALDO_BANCO  # noqa: E402  (una sola consulta del saldo)

LOG_FILE = PROJECT_ROOT / "logs" / "sync_nube.log"
SQL_VIEWS = PROJECT_ROOT / "scripts" / "migrate_nube_views.sql"
SQL_CHAT = PROJECT_ROOT / "scripts" / "migrate_nube_chat.sql"
SQL_TAREAS = PROJECT_ROOT / "scripts" / "migrate_nube_tareas.sql"

# Orden de carga: padres antes que hijos (FKs). El TRUNCATE va en una sola
# sentencia con todas, asi Postgres resuelve las dependencias entre ellas.
# movimientos_banco entra por la FK de conciliaciones (y aporta el saldo diario).
TABLAS_ORDEN = ["clientes", "ventas", "productos", "movimientos_banco",
                "conciliaciones", "cuentas_por_pagar"]
# Vistas locales que se materializan como tablas en la nube:
# destino -> (vista fuente, columnas explicitas). Columnas fijas: si la vista
# local gana columnas, la replica no se rompe (el chat consulta solo estas).
VISTAS_REPLICADAS = {
    "costo_sku": ("vista_costo_sku",
                  ["codigo", "nombre_cerveza", "formato",
                   "costo_liquido_unitario", "costo_envasado_unitario",
                   "costo_total_unitario"]),
    # Traduccion nombre-escrito -> cerveza. Sin esto el chat del telefono agrupa
    # por el nombre crudo y parte las unidades de cada cerveza entre sus erratas
    # ("Barril 30L APA" y "Barril 30L  APA" son dos filas para Postgres).
    "linea_canonica": ("linea_canonica",
                       ["linea_id", "tipo_documento", "folio", "nombre_producto",
                        "cerveza", "formato", "litros", "clase"]),
    # Dinero por cerveza (producto + la logistica que le toca). `calidad` viaja
    # si o si: sin ella el telefono no puede decir que parte del monto es
    # estimada, y una cifra de plata por producto no sale sola.
    "ingreso_producto": ("v_ingreso_producto",
                         ["tipo_documento", "folio", "fecha_evento",
                          "rut_cliente", "razon_social", "cerveza", "formato",
                          "litros", "unidades", "ingreso_neto_atribuido",
                          "logistica_atribuida", "fuente", "metodo",
                          "calidad"]),
}
LOTE = 1000
TIMEOUT_PG_DUMP = 120

# Prerequisitos del esquema que pg_dump -t NO incluye (viven fuera de las
# tablas): la extension de indices trigram y la funcion de los triggers
# updated_at. Definicion copiada literal de la BD local (pg_get_functiondef).
SQL_PREREQUISITOS = """
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE OR REPLACE FUNCTION public.update_updated_at_column()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$function$;
"""


def _load_env():
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        with open(env_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def log(mensaje):
    """Imprime y anexa a logs/sync_nube.log con timestamp."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    linea = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {mensaje}"
    print(linea)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


def conectar_local():
    return psycopg2.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ.get("DB_NAME", "dte_facturas_chile"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ["DB_PASSWORD"],
    )


def conectar_nube():
    url = os.environ.get("INSFORGE_DB_URL")
    if not url:
        raise RuntimeError("Falta INSFORGE_DB_URL en el .env")
    return psycopg2.connect(url)


def sql_insert(tabla, columnas):
    """SQL de insert masivo para execute_values. `tabla` y `columnas` vienen
    de TABLAS_ORDEN y de cursor.description (nunca de input externo)."""
    return f"INSERT INTO {tabla} ({', '.join(columnas)}) VALUES %s"


def leer_tabla(cur_local, tabla):
    cur_local.execute(f"SELECT * FROM {tabla}")
    columnas = [d[0] for d in cur_local.description]
    return columnas, cur_local.fetchall()


def replicar_tabla(cur_nube, tabla, columnas, filas):
    execute_values(cur_nube, sql_insert(tabla, columnas), filas, page_size=LOTE)


def leer_vista(cur_local, vista, columnas):
    """Lee una vista local con columnas EXPLICITAS (nunca SELECT *: la vista
    puede tener columnas extra que la tabla replica no conoce)."""
    cur_local.execute(f"SELECT {', '.join(columnas)} FROM {vista}")
    return cur_local.fetchall()


def obtener_saldo_banco(cur_local):
    """Saldo de la casilla 'Saldo Total' de la última cartola (misma consulta
    que app/negocio/flujo.py). La tabla NO se replica; solo viaja este valor,
    que el flujo de la nube usa como saldo inicial."""
    cur_local.execute(SQL_SALDO_BANCO)
    fila = cur_local.fetchone()
    if fila:
        return float(fila[0]), fila[1]
    return None, None


def guardar_meta(cur_nube, clave, valor):
    cur_nube.execute("""
        INSERT INTO sync_meta (clave, valor, actualizado)
        VALUES (%s, %s, now())
        ON CONFLICT (clave) DO UPDATE
        SET valor = EXCLUDED.valor, actualizado = now()
    """, (clave, json.dumps(valor, default=str)))


def sync(conn_local, conn_nube, ahora=None):
    """Replica todas las tablas en UNA transaccion en la nube.
    Devuelve {tabla: filas_copiadas}."""
    ahora = ahora or datetime.now()
    total = {}
    with conn_local.cursor() as cur_local:
        with conn_nube:  # commit al salir sin excepcion; rollback si falla
            with conn_nube.cursor() as cur_nube:
                todas = TABLAS_ORDEN + list(VISTAS_REPLICADAS)
                cur_nube.execute(f"TRUNCATE {', '.join(todas)}")
                for tabla in TABLAS_ORDEN:
                    columnas, filas = leer_tabla(cur_local, tabla)
                    if filas:
                        replicar_tabla(cur_nube, tabla, columnas, filas)
                    total[tabla] = len(filas)
                for destino, (fuente, columnas) in VISTAS_REPLICADAS.items():
                    filas = leer_vista(cur_local, fuente, columnas)
                    if filas:
                        replicar_tabla(cur_nube, destino, columnas, filas)
                    total[destino] = len(filas)
                saldo, fecha_saldo = obtener_saldo_banco(cur_local)
                guardar_meta(cur_nube, "saldo_banco",
                             {"saldo": saldo, "fecha": fecha_saldo})
                guardar_meta(cur_nube, "ultimo_sync",
                             {"momento": ahora.isoformat(timespec="seconds"),
                              "filas": total})
    return total


def limpiar_meta_comandos(sql):
    """Quita los meta-comandos de psql (lineas que parten con '\\', como
    \\restrict/\\unrestrict que emite pg_dump moderno): son instrucciones
    para psql, no SQL, y psycopg2 no los entiende."""
    return "\n".join(
        linea for linea in sql.splitlines()
        if not linea.lstrip().startswith("\\")
    )


def aplicar_esquema(conn_nube):
    """--init: aplica prerequisitos (extension pg_trgm y funcion de triggers),
    copia el esquema de las 6 tablas desde la BD local (pg_dump --schema-only,
    limpiado de meta-comandos de psql) y aplica las views.
    Bootstrap de UNA sola vez: si las tablas ya existen en la nube, falla y
    hace rollback -- borrar las tablas remotas antes de reintentar."""
    from backup_db import localizar_pg_dump  # reutiliza la autodeteccion
    pg_dump = localizar_pg_dump()
    env = {**os.environ, "PGPASSWORD": os.environ.get("DB_PASSWORD", "")}
    cmd = [str(pg_dump), "--schema-only", "--no-owner", "--no-privileges",
           "-h", os.environ.get("DB_HOST", "localhost"),
           "-p", os.environ.get("DB_PORT", "5432"),
           "-U", os.environ.get("DB_USER", "postgres"),
           "-d", os.environ.get("DB_NAME", "dte_facturas_chile")]
    for tabla in TABLAS_ORDEN:
        cmd += ["-t", tabla]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True,
                       errors="replace", timeout=TIMEOUT_PG_DUMP)
    if r.returncode != 0:
        raise RuntimeError(f"pg_dump --schema-only fallo: {r.stderr[:300]}")
    with conn_nube:
        with conn_nube.cursor() as cur:
            cur.execute(SQL_PREREQUISITOS)
            cur.execute(limpiar_meta_comandos(r.stdout))
            # El dump de pg_dump deja search_path vacio (set_config de
            # seguridad); restaurarlo para que las views se creen en public.
            cur.execute("SET search_path TO public")
            cur.execute(SQL_VIEWS.read_text(encoding="utf-8"))
    log("Esquema y views aplicados en la nube (--init)")


def aplicar_migraciones_chat(conn_nube):
    """Migraciones idempotentes aplicadas en CADA corrida (autoreparables):
    views canonicas + tabla costo_sku (SQL_VIEWS) y tablas propias de la nube
    (chat y tareas). chat_* nunca va en TABLAS_ORDEN (el sync la truncaria);
    costo_sku SI se trunca (es replica de la vista local, no estado nube)."""
    with conn_nube:
        with conn_nube.cursor() as cur:
            cur.execute(SQL_VIEWS.read_text(encoding="utf-8"))
            cur.execute(SQL_CHAT.read_text(encoding="utf-8"))
            cur.execute(SQL_TAREAS.read_text(encoding="utf-8"))


# Facturas (y NC) que todavía no tienen su fila en la capa de atribución.
SQL_FACTURAS_SIN_ATRIBUCION = """
    SELECT count(*) FROM ventas v
    WHERE NOT EXISTS (SELECT 1 FROM atribucion_documento a
                       WHERE a.folio::text = v.folio::text
                         AND a.tipo_documento::text = v.tipo_documento::text)
"""
TIMEOUT_ATRIBUCION_SEG = 300


def recalcular_atribucion():
    """Corre calcular_atribucion.py. Lanza RuntimeError si no terminó bien."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "calcular_atribucion.py")],
        cwd=str(PROJECT_ROOT), capture_output=True, text=True,
        timeout=TIMEOUT_ATRIBUCION_SEG, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        detalle = (proc.stdout or proc.stderr or "").strip()[-300:]
        raise RuntimeError(f"la atribución falló, no se publica: {detalle}")


def asegurar_atribucion(conn_local):
    """Recalcula la atribución si hay facturas sin ella, ANTES de publicar.

    La nube copia `v_ingreso_producto` tal cual: si la atribución quedó atrás
    (facturas importadas por consola, por otro agente o a mano), publicaría las
    ventas nuevas con el dinero por cerveza viejo. Pasó entre ago y nov de 2026
    con 90 facturas. Si el recálculo falla, la excepción corta el sync entero.
    """
    with conn_local.cursor() as cur:
        cur.execute(SQL_FACTURAS_SIN_ATRIBUCION)
        pendientes = cur.fetchone()[0]
    if pendientes:
        log(f"{pendientes} facturas sin atribución: recalculando antes de publicar")
        recalcular_atribucion()


def main(argv=None):
    """argv inyectable para los tests (pytest contamina sys.argv)."""
    inicio = time.monotonic()
    parser = argparse.ArgumentParser(description="Replica local -> InsForge")
    parser.add_argument("--init", action="store_true",
                        help="primera vez: crea esquema y views antes de sincronizar")
    args = parser.parse_args(argv)
    try:
        conn_local = conectar_local()
        try:
            # Va antes de conectar a la nube: aunque la nube esté caída, la
            # atribución local queda al día para el dashboard y el chat del PC.
            asegurar_atribucion(conn_local)
            conn_nube = conectar_nube()
            try:
                if args.init:
                    aplicar_esquema(conn_nube)
                aplicar_migraciones_chat(conn_nube)
                total = sync(conn_local, conn_nube)
            finally:
                conn_nube.close()
        finally:
            conn_local.close()
        duracion = round(time.monotonic() - inicio, 1)
        resumen = ", ".join(f"{t}={n}" for t, n in total.items())
        log(f"Sync OK en {duracion}s: {resumen}")
        return 0
    except Exception as e:
        log(f"ERROR (no fatal para el pipeline): {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
