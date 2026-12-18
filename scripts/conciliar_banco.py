#!/usr/bin/env python3
"""
conciliar_banco.py - Zigurat ERP
Concilia movimientos bancarios (transferencias recibidas) con facturas emitidas.

Algoritmo: se busca el calce MAS FUERTE, nunca el primero que aparezca.
La fuerza se ordena asi, de mas fuerte a mas debil:

  1. 1 factura del RUT que transfirio, por el monto exacto
  2. 1 factura de una empresa hermana (mismo grupo), por el monto exacto
  3. N facturas del RUT que transfirio, que sumadas dan el monto
  4. N facturas de una empresa hermana, que sumadas dan el monto
  (hasta N = MAX_COMBO; mas alla de eso la "coincidencia" ya no es evidencia)

Si en el nivel ganador hay varias opciones, desempata el PATRON DE PAGO del
cliente: gana la factura cuya antiguedad queda mas cerca del promedio de dias
que ese cliente demora en pagar. Antes ganaba siempre la mas antigua (FIFO) y
eso premiaba a la factura equivocada cuando habia dos del mismo monto.

Dos reglas que acotan la busqueda antes de empezar:
  * una factura emitida DESPUES del abono no entra: nadie paga lo que no existe
  * una factura ya asignada en esta corrida no se vuelve a ofrecer: dos abonos
    iguales del mismo grupo no pueden pagar la misma factura

Modo interactivo: muestra reporte completo y pide confirmacion antes de guardar.

Uso:
    python scripts/conciliar_banco.py
    python scripts/conciliar_banco.py --simular  (solo reporta, no escribe nada)
    python scripts/conciliar_banco.py --auto     (no pide confirmacion, para tests)
"""

import os
import sys
from pathlib import Path
from itertools import combinations

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from _console import force_utf8              # ejecutado como script
    from _wiki import actualizar_fichas
except ImportError:
    from scripts._console import force_utf8      # importado como paquete (tests)
    from scripts._wiki import actualizar_fichas

force_utf8()

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    print("ERROR: Falta psycopg2.")
    sys.exit(1)

from app.negocio.grupos_empresas import grupo_de, ruts_hermanos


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

TOLERANCIA = 200  # pesos de diferencia permitida por redondeos
MAX_COMBO = 6     # mas facturas que esto y la suma ya no prueba nada
OPERACIONES_EN_REVISION = {
    # El código bancario permanece estable aunque se vuelva a importar el abono.
    "616892271": "Confirmar si pagó el folio 4805 o los folios 4823 y 4833.",
}


def motivo_revision(movimiento):
    codigo = str(movimiento.get("codigo_transferencia") or "").strip()
    motivo = OPERACIONES_EN_REVISION.get(codigo)
    return f"Operación {codigo} en revisión: {motivo}" if motivo else None


def normalizar_rut(rut):
    """Normaliza un RUT al formato canonico '76364354-9' (sin puntos, con guion).

    El guion importa: `movimientos_banco` guardo RUTs de las dos formas
    ('772200692' y '77220069-2') y `ventas.rut_cliente` los tiene siempre con
    guion. Comparar sin normalizar dejaba 318 abonos por $47,7 millones sin
    poder calzar con ningun cliente (medido el 2026-11-30).
    """
    if not rut:
        return None
    s = str(rut).strip().upper().replace(".", "").replace("-", "")
    if len(s) < 2:
        return s or None
    return f"{s[:-1]}-{s[-1]}"


def monto_pendiente(factura):
    """Retorna el monto pendiente real de cobro (usando ajuste si existe)."""
    ajustado = factura.get('monto_total_ajustado')
    if ajustado is not None:
        return float(ajustado)
    return float(factura['monto_total'])


def facturas_cobrables(facturas, fecha_abono):
    """Facturas que este abono PUDO haber pagado: emitidas en o antes de su fecha.

    Nadie paga una factura que todavia no existe. El conciliador no lo
    verificaba y la bolsa de abonos sin conciliar arranca en enero de 2024,
    asi que emparejaba abonos viejos con las facturas de noviembre de 2026 que
    quedaban pendientes: en la simulacion del 2026-11-30 los 13 calces que
    proponia eran de ese tipo, 16 facturas que habrian quedado con una
    fecha_pago ANTERIOR a su emision y dias_pago negativo.

    Importa doble ahora: el desempate por patron de pago se calcula sobre el
    promedio de dias_pago, asi que un dias_pago negativo no es solo una fila
    fea, es ruido en el criterio con que se elige la siguiente factura.
    """
    return [f for f in facturas if f['fecha'] <= fecha_abono]


def combos_que_calzan(monto_transferencia, facturas, n):
    """Todos los subconjuntos de `n` facturas cuya suma calza con el monto.

    Devuelve TODOS (no el primero) porque la decision de cual gana no es de la
    busqueda: es del desempate. Con un maximo de 7 facturas pendientes por
    cliente, enumerar es mas barato que razonar sobre el orden.
    """
    calzan = []
    for combo in combinations(facturas, n):
        suma = sum(monto_pendiente(f) for f in combo)
        if abs(suma - monto_transferencia) <= TOLERANCIA:
            calzan.append(list(combo))
    return calzan


def dias_de_pago(combo, fecha_abono):
    """Dias promedio entre la emision de las facturas del combo y el abono."""
    dias = [(fecha_abono - f['fecha']).days for f in combo]
    return sum(dias) / len(dias)


def desempatar(combos, fecha_abono, avg_dias):
    """Elige entre varios combos que calzan por el mismo monto.

    Retorna (combo_elegido, metodo), donde metodo es:
      None          -> no habia nada que desempatar
      'patron_pago' -> gano la que queda mas cerca del promedio de dias de pago
      'fifo'        -> no hay promedio para ese cliente; gana la mas antigua

    El patron de pago le gana a FIFO porque FIFO no es informacion: es el orden
    en que estaban en la lista. Ebano (77352780-6) paga entre 6 y 9 dias; el
    unico abono de $188.750 del 2026 calzaba con dos facturas del mismo monto y
    FIFO le dio la de 54 dias en vez de la de 5. El monto adeudado quedaba igual,
    pero el 54 ensucia el promedio con que se proyecta la caja.
    """
    if len(combos) == 1:
        return combos[0], None

    # FIFO como criterio de base y como desempate del desempate: deja el
    # resultado determinista cuando dos combos puntuan identico.
    por_antiguedad = sorted(combos, key=lambda c: min(f['fecha'] for f in c))

    if avg_dias is None:
        return por_antiguedad[0], 'fifo'

    elegido = min(por_antiguedad,
                  key=lambda c: abs(dias_de_pago(c, fecha_abono) - avg_dias))
    return elegido, 'patron_pago'


def buscar_calce(mov, facturas_por_rut, avg_por_rut):
    """Busca el calce mas fuerte para un abono. Retorna un dict o None.

    Recorre los niveles de fuerza en orden (ver el encabezado del modulo) y se
    queda con el PRIMER nivel que tenga alguna opcion. Que el RUT propio vaya
    antes que el hermano dentro de cada tamano, y no antes de todo, es lo que
    arregla el caso real: el abono de $310.002 del 2026-11-12 de Inversiones no
    tenia ninguna factura propia por ese monto, pero si dos que sumadas daban
    justo eso, mientras A&C tenia una exacta (folio 4805) sin pagar. Este
    orden prioriza candidatos y no acredita el destino del abono. El caso
    del 12-nov está en revisión y se excluye antes de proponer un calce.
    """
    rut_propio = normalizar_rut(mov['rut_emisor'])
    monto = float(mov['monto_abono'])

    # (rut de las facturas, es_cruzado): el propio primero, hermanos despues
    candidatos = [(rut_propio, False)]
    candidatos += [(hermano, True) for hermano in ruts_hermanos(rut_propio)]

    for n in range(1, MAX_COMBO + 1):
        for rut_facturado, cruzado in candidatos:
            facturas = facturas_cobrables(
                facturas_por_rut.get(rut_facturado, []), mov['fecha'])
            if n > len(facturas):
                continue
            combos = combos_que_calzan(monto, facturas, n)
            if not combos:
                continue
            combo, metodo = desempatar(combos, mov['fecha'],
                                       avg_por_rut.get(rut_facturado))
            return {
                'facturas':      combo,
                'rut_facturado': rut_facturado,
                'rut_pagador':   rut_propio,
                'cruzado':       cruzado,
                'grupo':         grupo_de(rut_propio) if cruzado else None,
                'desempate':     metodo,
                'candidatos':    len(combos),
            }

    return None


def facturas_visibles(mov, facturas_por_rut):
    """Facturas que el abono podia mirar: las del RUT propio + las del grupo."""
    rut = normalizar_rut(mov['rut_emisor'])
    visibles = list(facturas_por_rut.get(rut, []))
    for hermano in ruts_hermanos(rut):
        visibles += facturas_por_rut.get(hermano, [])
    return visibles


def obtener_movimientos_pendientes(cur):
    """Retorna movimientos bancarios no conciliados con monto_abono > 0."""
    cur.execute("""
        SELECT id, fecha, rut_emisor, nombre_emisor, monto_abono, codigo_transferencia
        FROM movimientos_banco
        WHERE conciliado = FALSE
          AND monto_abono > 0
        ORDER BY fecha, rut_emisor, id
    """)
    return cur.fetchall()


def obtener_facturas_pendientes(cur):
    """
    Retorna facturas sin fecha_pago agrupadas por rut_cliente normalizado.
    """
    cur.execute("""
        SELECT
            folio,
            fecha,
            rut_cliente,
            razon_social_receptor,
            COALESCE(monto_total_ajustado, monto_total) AS monto_total_ajustado,
            monto_total
        FROM ventas
        WHERE fecha_pago IS NULL
          AND tipo_documento != '61'
          AND COALESCE(monto_total_ajustado, monto_total) > 0
        ORDER BY rut_cliente, fecha
    """)
    rows = cur.fetchall()

    por_rut = {}
    for row in rows:
        rut = normalizar_rut(row['rut_cliente'])
        if rut not in por_rut:
            por_rut[rut] = []
        por_rut[rut].append(dict(row))

    return por_rut


def _descartar(facturas_por_rut, rut, folios):
    """Saca de la bolsa las facturas ya asignadas en esta corrida."""
    facturas_por_rut[rut] = [f for f in facturas_por_rut.get(rut, [])
                             if f['folio'] not in folios]


def analizar(movimientos, facturas_por_rut, avg_por_rut=None):
    """
    Clasifica cada movimiento en exactos, sin_match, o sin_cliente.

    `avg_por_rut` es {rut_cliente: promedio de dias de pago}, de
    `flujo.obtener_avg_dias_por_cliente`. Sin el, el desempate cae a FIFO.

    Consume las facturas que va asignando: dos abonos del mismo monto (caso
    tipico de las empresas hermanas, que facturan el mismo dia por el mismo
    valor) no pueden quedar pegados a la misma factura. El segundo cae en
    sin_match y se revisa a mano, que es mejor que una fecha_pago inventada.
    """
    avg_por_rut = avg_por_rut or {}
    disponibles = {rut: list(fs) for rut, fs in facturas_por_rut.items()}

    exactos = []
    sin_match = []
    sin_cliente = []

    for mov in movimientos:
        if motivo_revision(mov):
            sin_match.append((dict(mov), []))
            continue

        # El cliente "no tiene facturas pendientes" se juzga contra la bolsa
        # original: si las tenia y se las llevo otro abono de esta corrida, el
        # movimiento va a revision manual, no a la lista de los que no deben nada.
        visibles = facturas_visibles(mov, facturas_por_rut)
        if not visibles:
            sin_cliente.append(mov)
            continue

        calce = buscar_calce(mov, disponibles, avg_por_rut)
        if calce:
            exactos.append((dict(mov), calce))
            _descartar(disponibles, calce['rut_facturado'],
                       {f['folio'] for f in calce['facturas']})
        else:
            sin_match.append((dict(mov), visibles))

    return exactos, sin_match, sin_cliente


def fmt_pesos(n):
    """Formatea numero como pesos chilenos."""
    return "$" + "{:,.0f}".format(float(n)).replace(",", ".")


def _linea_calce(mov, calce):
    """Lineas del reporte para un calce encontrado."""
    facturas = calce['facturas']
    folios = ", ".join(str(f['folio']) for f in facturas)
    suma = sum(monto_pendiente(f) for f in facturas)
    diff = abs(suma - float(mov['monto_abono']))

    lineas = [f"  {mov['fecha']} | {mov['nombre_emisor']}",
              f"    Monto recibido: {fmt_pesos(mov['monto_abono'])}",
              f"    Cubre {len(facturas)} factura(s): folio(s) {folios}",
              f"    Cliente: {facturas[0]['razon_social_receptor']}"]

    if calce['cruzado']:
        lineas.append(f"    [CRUZADO] pago {calce['rut_pagador']} una factura de "
                      f"{calce['rut_facturado']} (grupo {calce['grupo']})")
    if calce['desempate']:
        lineas.append(f"    [DESEMPATE: {calce['desempate']}] habia "
                      f"{calce['candidatos']} opciones por el mismo monto")
    if len(facturas) > 1 or diff > 0:
        lineas.append(f"    Suma facturas: {fmt_pesos(suma)}  (diff: {fmt_pesos(diff)})")

    return lineas


def mostrar_reporte(exactos, sin_match, sin_cliente):
    """Imprime el reporte de conciliacion."""
    sep = "=" * 70

    print()
    print(sep)
    print("REPORTE DE CONCILIACION BANCARIA")
    print(sep)
    print()

    cruzados = sum(1 for _, c in exactos if c['cruzado'])
    desempatados = sum(1 for _, c in exactos if c['desempate'])

    print(f"[OK] MATCHES ENCONTRADOS ({len(exactos)})")
    if cruzados or desempatados:
        print(f"     de esos: {cruzados} cruzado(s) entre empresas hermanas, "
              f"{desempatados} desempatado(s)")
    print("-" * 70)
    if exactos:
        for mov, calce in exactos:
            for linea in _linea_calce(mov, calce):
                print(linea)
            print()
    else:
        print("  (ninguno)")
        print()

    print(f"[!] SIN MATCH - REVISION MANUAL ({len(sin_match)})")
    print("-" * 70)
    if sin_match:
        for mov, facturas in sin_match:
            revision = motivo_revision(mov)
            if revision:
                print(f"  [EN REVISIÓN] {revision}")
                continue
            folios = [f['folio'] for f in facturas]
            montos = [fmt_pesos(monto_pendiente(f)) for f in facturas]
            print(f"  {mov['fecha']} | {mov['nombre_emisor']}")
            print(f"    Monto recibido: {fmt_pesos(mov['monto_abono'])}")
            print(f"    Facturas pendientes: folios {folios}")
            print(f"    Montos pendientes:   {montos}")
            print(f"    -> Conciliar manualmente en la BD")
            print()
    else:
        print("  (ninguno)")
        print()

    print(f"[i] TRANSFERENCIAS SIN FACTURAS PENDIENTES ({len(sin_cliente)})")
    print("-" * 70)
    if sin_cliente:
        for mov in sin_cliente:
            print(f"  {mov['fecha']} | {mov['nombre_emisor']} | {fmt_pesos(mov['monto_abono'])}")
    else:
        print("  (ninguno)")
    print()


def confirmar():
    """Pide confirmacion al usuario. Retorna True si confirma."""
    while True:
        resp = input("Confirmar conciliacion de los matches encontrados? [s/N]: ").strip().lower()
        if resp in ('s', 'si', 'y', 'yes'):
            return True
        if resp in ('n', 'no', ''):
            return False
        print("  Responde 's' para confirmar o 'n' para cancelar.")


def aplicar_conciliacion(cur, exactos):
    """
    Aplica la conciliacion:
    - INSERT en conciliaciones (con rut_pagador, metodo_calce y desempate,
      para poder auditar despues de donde salio cada fecha_pago)
    - UPDATE ventas.fecha_pago y dias_pago
    - UPDATE movimientos_banco.conciliado = TRUE
    """
    # Valida todo el lote antes de escribir, incluso para propuestas anteriores.
    for mov, _ in exactos:
        revision = motivo_revision(mov)
        if revision:
            raise ValueError(revision)

    for mov, calce in exactos:
        metodo = 'grupo_empresas' if calce['cruzado'] else 'rut_propio'

        for factura in calce['facturas']:
            cur.execute("""
                INSERT INTO conciliaciones
                    (folio_venta, movimiento_banco_id, monto_aplicado,
                     fecha_conciliacion, rut_pagador, metodo_calce, desempate)
                VALUES (%s, %s, %s, NOW(), %s, %s, %s)
                ON CONFLICT DO NOTHING
            """, (factura['folio'], mov['id'], monto_pendiente(factura),
                  calce['rut_pagador'], metodo, calce['desempate']))

            cur.execute("""
                UPDATE ventas
                SET fecha_pago = %s,
                    dias_pago  = %s::date - fecha
                WHERE folio = %s
                  AND tipo_documento != '61'
            """, (mov['fecha'], mov['fecha'], factura['folio']))

        cur.execute("""
            UPDATE movimientos_banco
            SET conciliado = TRUE
            WHERE id = %s
        """, (mov['id'],))


def main():
    auto = '--auto' in sys.argv
    simular = '--simular' in sys.argv

    print("=" * 70)
    print("ZIGURAT ERP - Conciliacion Bancaria")
    if simular:
        print("MODO SIMULACION - no se escribe nada en la base")
    print("=" * 70)
    print()

    try:
        conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
    except psycopg2.OperationalError as e:
        print(f"ERROR: No se pudo conectar a PostgreSQL: {e}")
        sys.exit(1)

    print(f"Conectado a: {DB_CONFIG['dbname']}")

    try:
        from app.negocio import flujo

        with conn.cursor() as cur:
            movimientos = obtener_movimientos_pendientes(cur)
            facturas_por_rut = obtener_facturas_pendientes(cur)
            avg_por_rut = flujo.obtener_avg_dias_por_cliente(cur)

        print(f"  Movimientos sin conciliar: {len(movimientos)}")
        print(f"  Clientes con facturas pendientes: {len(facturas_por_rut)}")
        print(f"  Clientes con patron de pago conocido: {len(avg_por_rut)}")

        if not movimientos:
            print()
            print("No hay movimientos pendientes de conciliar.")
            print("Usa /importar-transferencias para cargar el Excel del banco.")
            return

        exactos, sin_match, sin_cliente = analizar(movimientos, facturas_por_rut,
                                                   avg_por_rut)
        mostrar_reporte(exactos, sin_match, sin_cliente)

        if not exactos:
            print("No hay matches para conciliar automaticamente.")
            return

        total_facturas = sum(len(c['facturas']) for _, c in exactos)
        print(f"Se van a conciliar {len(exactos)} transferencias")
        print(f"(Facturas a marcar como pagadas: {total_facturas})")
        print()

        if simular:
            print("[SIMULACION] Nada de lo anterior se escribio.")
            print("Quita --simular para aplicarlo.")
            return

        if auto or confirmar():
            with conn:
                with conn.cursor() as cur:
                    aplicar_conciliacion(cur, exactos)

            print()
            print("Conciliacion guardada exitosamente")
            print(f"  Transferencias conciliadas: {len(exactos)}")
            print(f"  Facturas marcadas como pagadas: {total_facturas}")

            # La ficha del cliente es lo que se mira antes de cobrar, y una
            # deuda que ya se pago ahi es un WhatsApp de mas para el socio.
            actualizar_fichas(
                [f['rut_cliente'] for _, calce in exactos
                 for f in calce['facturas']],
                origen="conciliar_banco")
        else:
            print()
            print("Conciliacion cancelada. No se guardo nada.")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
