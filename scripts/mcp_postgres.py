#!/usr/bin/env python3
"""Servidor MCP de SOLO LECTURA sobre la BD local, para Claude Code.

Reemplaza a `@modelcontextprotocol/server-postgres` (2026-11-29) por tres
razones:
  1. Ese paquete está archivado: nadie le corrige fallas, y tiene publicada una
     forma de salirse de su modo de solo lectura.
  2. Se ejecutaba con `npx -y`, que baja de npm la última versión en cada
     sesión: quien se adueñara del paquete recibía la BD.
  3. La clave de la BD iba escrita en `.mcp.json`. Acá se lee de `.env`.

Sin dependencias, igual que el agente del chat: el protocolo es JSON-RPC 2.0,
un mensaje por línea en stdin/stdout. La consulta la ejecuta
`ejecutar_sql_local` del orquestador, así el blindaje (una sola sentencia
SELECT/WITH, sesión `readonly` de Postgres, timeout y tope de filas) vive en un
solo lugar para el chat del dashboard y para Claude Code.

Se registra en `.mcp.json`:
    "postgres": {"command": "python", "args": ["scripts/mcp_postgres.py"]}
Mismo nombre de servidor y de tool que el anterior (`mcp__postgres__query`,
parámetro `sql`), así skills y permisos guardados no cambian.
"""
import contextlib
import json
import sys
from pathlib import Path

PROTOCOLO_DEFAULT = "2025-06-18"
VERSION = "1.0"

# Códigos de error estándar de JSON-RPC 2.0.
JSON_INVALIDO = -32700
METODO_NO_ENCONTRADO = -32601
PARAMETROS_INVALIDOS = -32602

TOOL_QUERY = {
    "name": "query",
    "description": ("Ejecuta UNA consulta SQL de solo lectura (SELECT o WITH) en la "
                    "BD local dte_facturas_chile. Postgres rechaza cualquier "
                    "escritura. Devuelve hasta 200 filas en JSON."),
    "inputSchema": {
        "type": "object",
        "properties": {"sql": {"type": "string", "description": "Consulta SELECT o WITH"}},
        "required": ["sql"],
    },
}


def _ok(id_, resultado):
    return {"jsonrpc": "2.0", "id": id_, "result": resultado}


def _error(id_, codigo, mensaje):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def _llamar_tool(id_, params, ejecutor):
    """tools/call: corre la consulta y la devuelve como texto."""
    if params.get("name") != "query":
        return _error(id_, PARAMETROS_INVALIDOS, f"tool desconocida: {params.get('name')}")
    sql = (params.get("arguments") or {}).get("sql", "")
    try:
        texto = ejecutor(sql)
    except Exception as e:
        # Un fallo de la BD se informa como error de la tool, no tumba el servidor.
        texto = f"Error ejecutando SQL: {e}"
    return _ok(id_, {"content": [{"type": "text", "text": texto}],
                     "isError": texto.startswith("Error")})


def responder(mensaje, ejecutor):
    """Respuesta a un mensaje JSON-RPC, o None si es una notificación."""
    metodo, id_ = mensaje.get("method"), mensaje.get("id")
    params = mensaje.get("params") or {}
    if id_ is None:
        return None                      # notificación: no lleva respuesta
    if metodo == "initialize":
        return _ok(id_, {"protocolVersion": params.get("protocolVersion", PROTOCOLO_DEFAULT),
                         "capabilities": {"tools": {}},
                         "serverInfo": {"name": "zigurat-postgres", "version": VERSION}})
    if metodo == "ping":
        return _ok(id_, {})
    if metodo == "tools/list":
        return _ok(id_, {"tools": [TOOL_QUERY]})
    if metodo == "tools/call":
        return _llamar_tool(id_, params, ejecutor)
    return _error(id_, METODO_NO_ENCONTRADO, f"método no soportado: {metodo}")


def procesar_linea(linea, ejecutor):
    """Una línea de stdin → la línea a escribir en stdout (o None)."""
    try:
        mensaje = json.loads(linea)
    except json.JSONDecodeError as e:
        return json.dumps(_error(None, JSON_INVALIDO, f"JSON inválido: {e}"))
    respuesta = responder(mensaje, ejecutor)
    return None if respuesta is None else json.dumps(respuesta, ensure_ascii=False)


def _ejecutor_real():
    """Importa el blindaje del orquestador. Cualquier print que haga va a stderr:
    stdout es el canal del protocolo y una línea ajena lo rompe."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    with contextlib.redirect_stdout(sys.stderr):
        from app.agent.orchestrator import ejecutar_sql_local

    def ejecutar(sql):
        with contextlib.redirect_stdout(sys.stderr):
            return ejecutar_sql_local(sql)
    return ejecutar


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    ejecutor = _ejecutor_real()
    for linea in sys.stdin:
        if not linea.strip():
            continue
        salida = procesar_linea(linea, ejecutor)
        if salida is not None:
            sys.stdout.write(salida + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
