# tests/test_mcp_postgres.py
"""Servidor MCP propio de solo lectura (scripts/mcp_postgres.py).

Reemplaza a @modelcontextprotocol/server-postgres (2026-11-29): ese paquete
está archivado, se descargaba de npm en cada sesión con `npx -y` y llevaba la
clave de la BD escrita en `.mcp.json`. Se prueba el protocolo con un ejecutor
falso: la seguridad de la consulta es la de `ejecutar_sql_local`, que ya tiene
sus propios tests.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import mcp_postgres


def _responder(mensaje, ejecutor=lambda sql: "[]"):
    return mcp_postgres.responder(mensaje, ejecutor)


def test_initialize_devuelve_la_version_del_cliente_y_la_capacidad_de_tools():
    r = _responder({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})
    assert r["id"] == 1
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in r["result"]["capabilities"]


def test_las_notificaciones_no_se_responden():
    assert _responder({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_expone_una_sola_tool_query_con_parametro_sql():
    """Mismo nombre y parámetro que el servidor viejo: las skills y los permisos
    guardados (`mcp__postgres__query`) siguen funcionando sin tocarlos."""
    r = _responder({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = r["result"]["tools"]
    assert [t["name"] for t in tools] == ["query"]
    assert tools[0]["inputSchema"]["required"] == ["sql"]


def test_tools_call_pasa_el_sql_al_ejecutor_y_devuelve_texto():
    recibido = []

    def ejecutor(sql):
        recibido.append(sql)
        return '[{"n": 1}]'

    r = _responder({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "query", "arguments": {"sql": "SELECT 1 AS n"}}},
                   ejecutor)
    assert recibido == ["SELECT 1 AS n"]
    assert r["result"]["content"] == [{"type": "text", "text": '[{"n": 1}]'}]
    assert r["result"]["isError"] is False


def test_un_rechazo_del_blindaje_se_marca_como_error():
    r = _responder({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "query", "arguments": {"sql": "DELETE FROM ventas"}}},
                   lambda sql: "Error: solo se permiten consultas de lectura")
    assert r["result"]["isError"] is True


def test_una_excepcion_del_ejecutor_no_mata_el_servidor():
    def explota(sql):
        raise RuntimeError("la BD no responde")

    r = _responder({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                    "params": {"name": "query", "arguments": {"sql": "SELECT 1"}}},
                   explota)
    assert r["result"]["isError"] is True
    assert "la BD no responde" in r["result"]["content"][0]["text"]


def test_tool_desconocida_y_metodo_desconocido_son_errores_jsonrpc():
    r = _responder({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                    "params": {"name": "borrar_todo", "arguments": {}}})
    assert r["error"]["code"] == mcp_postgres.PARAMETROS_INVALIDOS

    r = _responder({"jsonrpc": "2.0", "id": 7, "method": "resources/list"})
    assert r["error"]["code"] == mcp_postgres.METODO_NO_ENCONTRADO


def test_ping_responde_vacio():
    assert _responder({"jsonrpc": "2.0", "id": 8, "method": "ping"})["result"] == {}


def test_procesar_linea_tolera_json_roto():
    r = json.loads(mcp_postgres.procesar_linea("{no es json", lambda s: "[]"))
    assert r["error"]["code"] == mcp_postgres.JSON_INVALIDO
