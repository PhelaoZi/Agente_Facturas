"""Capa de datos de solo lectura para el brief diario.

Cada función recibe un cursor (RealDictCursor) y devuelve estructuras Python
simples y ya agregadas, listas para renderizar. Reglas canónicas del proyecto:
- Monto real = COALESCE(monto_total_ajustado, monto_total)
- Excluir Notas de Crédito: tipo_documento != 61
- Estado de cobro: fecha_pago IS NULL = pendiente
- Excluir clientes 'incobrable' de los totales de deuda
"""


def resumen_cobranza(cur):
    """Deuda total pendiente y su desglose por antigüedad (aging buckets)."""
    cur.execute("""
        SELECT (CURRENT_DATE - v.fecha) AS dias,
               COALESCE(v.monto_total_ajustado, v.monto_total) AS total
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND v.fecha_pago IS NULL
          AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
          AND COALESCE(c.estado, '') <> 'incobrable'
    """)
    buckets = {"al_dia": 0, "d1_30": 0, "d31_60": 0, "d60_mas": 0}
    total = 0
    filas = cur.fetchall()
    for f in filas:
        dias = int(f["dias"])
        monto = float(f["total"])
        total += monto
        if dias <= 0:
            buckets["al_dia"] += monto
        elif dias <= 30:
            buckets["d1_30"] += monto
        elif dias <= 60:
            buckets["d31_60"] += monto
        else:
            buckets["d60_mas"] += monto
    return {"total": total, "n_facturas": len(filas), "buckets": buckets}


def top_deudores(cur, limite=5):
    """Top N clientes por deuda pendiente (suma de facturas sin pago)."""
    cur.execute("""
        SELECT c.razon_social,
               SUM(COALESCE(v.monto_total_ajustado, v.monto_total)) AS deuda,
               COUNT(*) AS n
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND v.fecha_pago IS NULL
          AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
          AND COALESCE(c.estado, '') <> 'incobrable'
        GROUP BY c.razon_social
        ORDER BY deuda DESC
        LIMIT %s
    """, (limite,))
    return [
        {"cliente": f["razon_social"], "deuda": float(f["deuda"]), "n": int(f["n"])}
        for f in cur.fetchall()
    ]


def facturas_vencidas(cur, dias=30):
    """Facturas pendientes con más de `dias` de antigüedad (morosos)."""
    cur.execute("""
        SELECT v.folio, v.fecha, c.razon_social,
               COALESCE(v.monto_total_ajustado, v.monto_total) AS total,
               (CURRENT_DATE - v.fecha) AS dias_vencida
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND v.fecha_pago IS NULL
          AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
          AND COALESCE(c.estado, '') <> 'incobrable'
          AND (CURRENT_DATE - v.fecha) > %s
        ORDER BY dias_vencida DESC
    """, (dias,))
    return [
        {"folio": f["folio"], "cliente": f["razon_social"],
         "total": float(f["total"]), "dias": int(f["dias_vencida"])}
        for f in cur.fetchall()
    ]


def cobrado_reciente(cur, dias=7):
    """Facturas cobradas en los últimos `dias` (fecha_pago reciente)."""
    cur.execute("""
        SELECT v.folio, v.fecha_pago, c.razon_social,
               COALESCE(v.monto_total_ajustado, v.monto_total) AS total
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND v.fecha_pago >= CURRENT_DATE - %s
        ORDER BY v.fecha_pago DESC
    """, (dias,))
    facturas = [
        {"folio": f["folio"], "cliente": f["razon_social"],
         "fecha_pago": f["fecha_pago"], "total": float(f["total"])}
        for f in cur.fetchall()
    ]
    return {
        "n": len(facturas),
        "total": sum(x["total"] for x in facturas),
        "facturas": facturas,
    }


def ventas_periodo(cur, dias=7):
    """Ventas emitidas (netas de NC) en los últimos `dias`."""
    cur.execute("""
        SELECT COUNT(*) AS n,
               COALESCE(SUM(COALESCE(v.monto_total_ajustado, v.monto_total)), 0) AS total
        FROM ventas v
        WHERE v.tipo_documento != 61
          AND v.fecha >= CURRENT_DATE - %s
    """, (dias,))
    f = cur.fetchone()
    return {"n": int(f["n"]), "total": float(f["total"])}


def clientes_inactivos(cur, dias=60, limite=10):
    """Clientes cuya última venta fue hace más de `dias` (posible churn).

    Orden ascendente por días: primero los que recién cruzaron el umbral,
    que son los más recuperables.
    """
    cur.execute("""
        SELECT c.razon_social, MAX(v.fecha) AS ultima_venta,
               (CURRENT_DATE - MAX(v.fecha)) AS dias_inactivo
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND COALESCE(c.estado, '') <> 'incobrable'
        GROUP BY c.razon_social
        HAVING (CURRENT_DATE - MAX(v.fecha)) > %s
        ORDER BY dias_inactivo ASC
        LIMIT %s
    """, (dias, limite))
    return [
        {"cliente": f["razon_social"], "ultima_venta": f["ultima_venta"],
         "dias": int(f["dias_inactivo"])}
        for f in cur.fetchall()
    ]


def deuda_cliente(cur, nombre):
    """Deuda pendiente de un cliente (por nombre o RUT).

    A diferencia de los totales globales, NO excluye 'incobrable': si se
    pregunta por un cliente puntual se muestra su deuda igual.
    """
    cur.execute("""
        SELECT v.folio, v.fecha, c.razon_social,
               COALESCE(v.monto_total_ajustado, v.monto_total) AS total,
               (CURRENT_DATE - v.fecha) AS dias_vencida
        FROM ventas v
        JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento != 61
          AND v.fecha_pago IS NULL
          AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
          AND (c.razon_social ILIKE %s OR v.rut_cliente ILIKE %s)
        ORDER BY v.fecha
    """, (f"%{nombre}%", f"%{nombre}%"))
    facturas = [
        {"folio": f["folio"], "fecha": f["fecha"], "cliente": f["razon_social"],
         "total": float(f["total"]), "dias": int(f["dias_vencida"])}
        for f in cur.fetchall()
    ]
    return {
        "nombre_consultado": nombre,
        "n_facturas": len(facturas),
        "total": sum(x["total"] for x in facturas),
        "facturas": facturas,
    }


def margenes_por_formato(cur, limite=6):
    """Margen por SKU, el más flaco primero, para el brief.

    Reutiliza `app.negocio.costos.margenes` —la MISMA función del panel y del
    chat— para que el brief no pueda dar una cifra distinta. Esa función ya
    deduce el precio de las facturas y nunca lo inventa: si un SKU no se ha
    vendido, el margen queda en None.

    Filtra los barriles PET porque comparten el costo del líquido con los de
    acero y repetirlos llena el brief de filas iguales: el envase PET lo paga el
    cliente en línea aparte.
    """
    from app.negocio import costos as _costos

    filas = _costos.margenes(cur)
    utiles = [f for f in filas if "pet" not in (f.get("formato") or "").lower()]

    con_precio = [f for f in utiles if f.get("margen_pct") is not None]
    sin_precio = [f for f in utiles if f.get("margen_pct") is None]
    con_precio.sort(key=lambda f: f["margen_pct"])

    return {
        "filas": con_precio[:limite],
        "sin_precio": [
            {"cerveza": f["cerveza"], "formato": f["formato"],
             "costo": f.get("costo_comparable")}
            for f in sin_precio
        ],
    }
