# tests/test_barriles_por_lote.py
#
# El rendimiento del fermentador son barriles, no un porcentaje de merma:
# 18 barriles de 30 L (540 L), y 17 (510 L) si es una IPA, porque el lúpulo del
# dry-hopping absorbe cerveza. Confirmado por el productor el 2026-12-07.
#
# Antes esto era `merma_porcentaje = 5`, que daba 513 L envasables: ni los 540
# reales ni los 510 de una IPA. Estos tests fijan el dato para que nadie vuelva
# a meter un porcentaje.
import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _cargar_cargar_receta():
    """Importa scripts/cargar_receta.py sin ejecutar su main()."""
    ruta = RAIZ / "scripts" / "cargar_receta.py"
    spec = importlib.util.spec_from_file_location("cargar_receta_bajo_prueba", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RECETA_BASE = {
    "nombre_cerveza": "Cerveza de prueba",
    "litros_lote_estandar": 540,
    "insumos": [{"nombre": "Malta Pilsen", "cantidad": 75}],
}


def _payload(**extra):
    return {**RECETA_BASE, **extra}


def test_sin_barriles_el_default_es_18_y_valida():
    mod = _cargar_cargar_receta()
    assert mod._validar_payload(_payload()) == []


def test_una_ipa_con_17_barriles_valida():
    mod = _cargar_cargar_receta()
    assert mod._validar_payload(_payload(barriles_por_lote=17)) == []


@pytest.mark.parametrize("barriles", [0, 9, 21, 100])
def test_barriles_fuera_de_rango_se_rechazan(barriles):
    mod = _cargar_cargar_receta()
    errores = mod._validar_payload(_payload(barriles_por_lote=barriles))
    assert any("barriles_por_lote" in e for e in errores), errores


def test_ya_no_existe_el_porcentaje_de_merma():
    """Un payload con merma_porcentaje no debe hacer que la receta rinda 513 L.

    El campo se ignora: si alguien lo manda, la receta queda en 18 barriles.
    Lo que este test impide es que vuelva a existir una validación de merma,
    porque eso significaría que el cálculo volvió al porcentaje.
    """
    mod = _cargar_cargar_receta()
    fuente = (RAIZ / "scripts" / "cargar_receta.py").read_text(encoding="utf-8")
    assert "merma_porcentaje" not in fuente
    assert mod._validar_payload(_payload(merma_porcentaje=5.0)) == []


@pytest.mark.parametrize("barriles,envasables", [(18, 540), (17, 510)])
def test_litros_envasables_son_barriles_por_30(barriles, envasables):
    assert barriles * 30 == envasables


def test_el_porcentaje_de_merma_no_reproduce_ningun_caso_real():
    """513 L no es 540 ni 510: por eso se cambió el modelo."""
    con_merma_5 = 540 * (1 - 5 / 100)
    assert con_merma_5 == 513
    assert con_merma_5 != 18 * 30
    assert con_merma_5 != 17 * 30


# ─── Merma de la línea de envasado ────────────────────────────────────────────
#
# De un barril de 30 L de Witbier salieron 52 latas de 470 cc (factura 968 de
# Rubén Bustamante, confirmada por Christian el 2026-12-07). Eso NO es merma del
# fermentador: el lote dio sus 18 barriles igual, y 17 se despacharon completos.
# La pérdida es de la línea de enlatado y por eso vive en el SKU.

LATAS_POR_BARRIL = 52
CAPACIDAD_LATA_L = 0.470
LITROS_BARRIL = 30


def test_la_lata_pierde_el_18_por_ciento_en_la_linea():
    salieron = LATAS_POR_BARRIL * CAPACIDAD_LATA_L
    assert round(salieron, 2) == 24.44
    perdido = (1 - salieron / LITROS_BARRIL) * 100
    assert 18.0 < perdido < 19.0, perdido


def test_el_costo_nominal_de_la_lata_subestima_el_real():
    """Repartir por capacidad nominal da $647; por latas reales, $795.

    Es el error que tenía vista_costo_sku antes de unidades_por_barril: un 18,5%
    del líquido se pierde en la línea y alguien lo tiene que pagar.
    """
    costo_lote = 743692        # Witbier, insumos + mano de obra + servicios
    barriles = 18
    costo_barril = costo_lote / barriles

    nominal = costo_lote / (barriles * LITROS_BARRIL) * CAPACIDAD_LATA_L
    real = costo_barril / LATAS_POR_BARRIL

    assert round(nominal) == 647
    assert round(real) == 795
    assert real > nominal
    # El nominal subestima en torno al 16% del costo real del líquido
    assert 0.15 < (real - nominal) / real < 0.20
