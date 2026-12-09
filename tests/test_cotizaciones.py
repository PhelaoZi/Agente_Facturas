from datetime import date
from decimal import Decimal

import pytest


def test_cotizacion_en_divisa_con_total_en_pesos():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    datos = leer_cotizacion('''
COTIZACIÓN
Bucarest SPA                                           # EST-001804
Cliente:                                                Fecha de la
Elaboradora y comercializadora vintage spa               Cotización : 04/12/2026
76308012-9
1   Lupulo Chinook - CLS    USD    1046.62     24.00    5.00   25,118.928    125,595
2   Lupulo Centennial       USD    1046.62     28.00    5.00   29,305.416    146,527
                                                               Subtotal     272,122
                                                               IVA (19%)     51,703
                                                                  Total    $323,825
''')
    assert datos['fecha_emision'] == date(2026, 12, 4)
    assert datos['folio'] == 'EST-001804'
    assert datos['total'] == Decimal('323825')
    assert datos['lineas'][0]['precio_original'] == Decimal('24.00')
    assert datos['lineas'][0]['precio_unitario'] == Decimal('25118.928')
    assert datos['lineas'][0]['unidad'] == 'kg'


def test_cotizacion_prost_con_valor_unitario_decimal_y_presentacion():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    datos = leer_cotizacion('''
COTIZACIÓN N°: 21420
MACC SPA
SEÑOR(ES): ELABORADORA Y COMERCIALIZADORA VINTAGE SPA      FECHA EMISIÓN: 08/04/2026
RUT: 76.308.012-9
SKU   Descripción   Cantidad   Valor Unitario   DESC.   Subtotal
MALT-008    Hojuelas de Cebada (1 kilo)      5     $ 1.512,61     $ 0     $ 7.563
Observaciones:                         NETO($)     $ 7.563
Vigencia de la cotización: 15 días desde la fecha de envío.
                                      I.V.A(19%)    $ 1.437
                                       TOTAL         $ 9.000
''')
    assert datos['rut_receptor'] == '76308012-9'
    assert datos['lineas'][0]['precio_unitario'] == Decimal('1512.61')
    assert datos['lineas'][0]['peso_presentacion_kg'] == Decimal('1')
    assert datos['iva'] == Decimal('1437')
    assert datos['fecha_vencimiento'] is None
    assert datos['vigencia_dias'] == 15


def test_rut_de_otro_comprador_impide_cargar_cotizacion():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    with pytest.raises(ValueError, match='otro destinatario'):
        leer_cotizacion('''
COTIZACIÓN N°: 21988
MACC SPA
SEÑOR(ES): BROTHERWOOD LA TIENDA SPA      FECHA EMISIÓN: 20/08/2026
RUT: 77.245.148-2
TOTAL $100.000
''')


def test_contacto_zigurat_no_reemplaza_rut_de_otro_comprador():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    with pytest.raises(ValueError, match='otro destinatario'):
        leer_cotizacion('''
Cotización # EST-044080
Almacen Cervecero SpA
Facturar a
BROTHERWOOD LA TIENDA SPA Rut: 77245148-2    Fecha : 30/04/2026
Contacto: Zigurat
Total CLP51.051
''')


def test_rango_de_fechas_rechaza_intervalo_invertido():
    from app.negocio.cotizaciones import filtros_listado

    with pytest.raises(ValueError, match='posterior'):
        filtros_listado({'desde': ['2026-12-04'], 'hasta': ['2026-11-01']})


def test_mismo_folio_emisiones_distintas_tienen_versiones_distintas():
    from app.negocio.cotizaciones import huella_version

    primera = {'proveedor': 'MACC SpA', 'folio': '16833', 'fecha_emision': date(2023, 5, 19)}
    segunda = dict(primera, fecha_emision=date(2023, 5, 22))
    assert huella_version(primera) != huella_version(segunda)
    assert huella_version(primera) == huella_version(dict(primera, titulo_fuente='otro nombre.pdf'))


def test_formato_historico_fecha_en_palabras_y_vigencia_habil():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    datos = leer_cotizacion('''
Cotización # EST-031499
Almacen Cervecero SpA
Facturar a
ELABORADORA Y COMERCIALIZADORA VINTAGE SPA     Fecha : 19 ago 2019
1   Malta Pilsen              2   27.000   54.000
Subtotal     54.000
IVA (19%)    10.260
Total     CLP64.260
Esta cotización tiene una validez de 5 días hábiles.
''')
    assert datos['fecha_emision'] == date(2019, 8, 19)
    assert datos['vigencia_texto'] == '5 días hábiles'
    assert datos['lineas'][0]['precio_unitario'] == Decimal('27000')


def test_formato_prost_anterior_no_exige_columna_de_descuento():
    from app.negocio.cotizaciones_parseo import leer_cotizacion

    datos = leer_cotizacion('''
COTIZACIÓN N°: 16833
MACC SPA
SEÑOR(ES): ELABORADORA Y COMERCIALIZADORA VINTAGE SPA      FECHA EMISIÓN: 22/05/2023
RUT: 76.308.012-9
MALT-P028    Malta Munich Patagonia Malt (10 kilos)   1,5       $ 10.504,2        $ 15.756
NETO($)     $ 15.756
I.V.A(19%)    $ 2.994
TOTAL     $ 18.750
''')
    assert datos['lineas'][0]['cantidad'] == Decimal('1.5')
    assert datos['lineas'][0]['importe'] == Decimal('15756')
