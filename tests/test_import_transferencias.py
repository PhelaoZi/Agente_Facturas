"""La carga de transferencias del Itaú: el RUT y de qué planilla viene.

Los dos errores que cubren estos tests entran callados y se notan semanas
después, cuando un abono no calza con ninguna factura o cuando las ventas
aparecen infladas.
"""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "import_transferencias", RAIZ / "scripts" / "import_transferencias.py")
it = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(it)


def test_busca_recibidas_en_la_carpeta_nueva_desde_otro_directorio(tmp_path, monkeypatch):
    raiz = tmp_path / "proyecto"
    nueva = raiz / "banco-itau" / "recibidas"
    antigua = raiz / "transferencias"
    realizadas = raiz / "banco-itau" / "realizadas"
    historicas = raiz / "banco-itau" / "historicas"
    for carpeta in (nueva, antigua, realizadas, historicas):
        carpeta.mkdir(parents=True)
    recibida = nueva / "recibidas.xls"
    for archivo in (recibida, antigua / "vieja.xls", realizadas / "pagos.xls",
                    historicas / "cartola.xls"):
        archivo.touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(it, "RAIZ", raiz, raising=False)

    assert it.encontrar_excels() == [recibida]


def test_conserva_carpeta_anterior_si_recibidas_esta_vacia(tmp_path, monkeypatch):
    (tmp_path / "banco-itau" / "recibidas").mkdir(parents=True)
    antigua = tmp_path / "transferencias"
    antigua.mkdir()
    recibida = antigua / "recibidas.xlsx"
    recibida.touch()
    monkeypatch.setattr(it, "RAIZ", tmp_path, raising=False)

    assert it.encontrar_excels() == [recibida]


# ─── El RUT ───────────────────────────────────────────────────────────────────
# Pandas lee la columna como float cuando la planilla trae filas de pie. El
# 2026-12-02 el RUT de Le Bistrot llegó '767142234.0', se guardó
# '767142234-0' —el dígito verificador corrido un lugar— y su abono de $39.130
# no calzó con ninguna de sus tres facturas pendientes.

@pytest.mark.parametrize("crudo,esperado", [
    ("767142234.0", "76714223-4"),      # float de pandas, como texto
    (767142234.0, "76714223-4"),        # float de pandas, como número
    ("767142234", "76714223-4"),        # sin guion, que es lo normal
    ("76714223-4", "76714223-4"),       # ya canónico
    ("76.714.223-4", "76714223-4"),     # con separadores de miles
    ("77290617K", "77290617-K"),        # dígito verificador K
    ("77290617k", "77290617-K"),
])
def test_el_rut_queda_canonico(crudo, esperado):
    assert it.normalizar_rut(crudo) == esperado


@pytest.mark.parametrize("vacio", [None, "", "   "])
def test_sin_rut_devuelve_none(vacio):
    assert it.normalizar_rut(vacio) is None


def test_el_cuerpo_del_rut_nunca_crece():
    """Un RUT chileno tiene 7 u 8 dígitos antes del guion. Si el normalizador
    deja 9, se comió el dígito verificador: ese es el bug exacto."""
    for crudo in ("767142234.0", "767142234", 767142234.0):
        cuerpo = it.normalizar_rut(crudo).split("-")[0]
        assert len(cuerpo) <= 8, f"{crudo!r} dejó un cuerpo de {len(cuerpo)} dígitos"


# ─── De qué planilla viene ────────────────────────────────────────────────────
# El portal exporta "Recibidas" y "Enviadas" con las mismas columnas Rut,
# Nombre y Monto; solo cambia "Banco origen" por "Banco destino". Cargar la de
# enviadas metería los pagos a proveedores como plata que entró: el 2026-12-02
# habrían sido $238.727 de ingresos falsos.

def _planilla(tmp_path, columnas, nombre="t.xlsx"):
    ruta = tmp_path / nombre
    filas = [["2026-12-01", "767142234", "Le Bistrot", "Banco X", 39130, "Ok", "622341224"]]
    cabecera = pd.DataFrame([[None] * len(columnas)] * 9)
    with pd.ExcelWriter(ruta) as w:
        cabecera.to_excel(w, index=False, header=False)
        pd.DataFrame(filas, columns=columnas).to_excel(
            w, index=False, startrow=9, sheet_name="Sheet1")
    return ruta


COLS_RECIBIDAS = ["Fecha", "Rut", "Nombre", "Banco origen", "Monto", "Estado",
                  "Código transferencia"]
COLS_ENVIADAS = ["Fecha", "Rut", "Nombre", "Banco destino", "Monto", "Estado",
                 "Código transferencia"]


def test_la_planilla_de_recibidas_se_lee(tmp_path):
    df = it.leer_excel(_planilla(tmp_path, COLS_RECIBIDAS))
    assert "banco_origen" in df.columns
    assert len(df) == 1


def test_la_planilla_de_enviadas_se_rechaza(tmp_path):
    """Son pagos a proveedores: cargarlos como abonos inventa ingresos."""
    with pytest.raises(SystemExit):
        it.leer_excel(_planilla(tmp_path, COLS_ENVIADAS))


def test_una_planilla_que_no_es_del_itau_se_rechaza(tmp_path):
    with pytest.raises(SystemExit):
        it.leer_excel(_planilla(tmp_path, ["Fecha", "Rut", "Nombre", "Otra",
                                           "Monto", "Estado", "Código"]))
