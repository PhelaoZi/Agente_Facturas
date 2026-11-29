"""Proyección operativa de caja con decisiones explícitas por factura."""

from calendar import monthrange
from datetime import date, timedelta

from app.negocio import flujo


NIVELES = {"alta", "media", "baja", "revisar"}
PLAZO_COBRO = 30
DIAS_REVISION_GASTO = 60


def inicio_caja(hoy):
    """Los domingos prepara la semana que empieza el lunes siguiente."""
    if hoy.weekday() == 6:
        return hoy + timedelta(days=1)
    return hoy - timedelta(days=hoy.weekday())


def _fecha(valor, nombre):
    try:
        return date.fromisoformat(str(valor))
    except ValueError as error:
        raise ValueError(f"{nombre} inválida.") from error


def _entero(valor, nombre):
    try:
        return int(str(valor))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{nombre} debe ser un número entero.") from error


def validar_plan(params):
    folio = _entero(params.get("folio"), "El folio")
    nivel = params.get("nivel")
    semana = _fecha(params.get("semana"), "Semana")
    fecha = _fecha(params["fecha_cobro"], "Fecha de cobro") if params.get("fecha_cobro") else None
    if folio <= 0 or nivel not in NIVELES or semana.weekday() != 0:
        raise ValueError("Elige una factura, una prioridad y una semana válida.")
    if fecha and not semana <= fecha <= semana + timedelta(days=6):
        raise ValueError("La fecha de cobro debe quedar dentro de la semana elegida.")
    return dict(folio=folio, nivel=nivel, semana=semana, fecha_cobro=fecha)


def guardar_plan(cur, plan, hoy=None):
    inicio = inicio_caja(hoy or date.today())
    if plan["semana"] not in (inicio, inicio + timedelta(days=7)):
        raise ValueError("La semana cambió. Actualiza la vista y vuelve a guardar.")
    if plan["fecha_cobro"] and plan["fecha_cobro"] < (hoy or date.today()):
        raise ValueError("Elige una fecha de cobro desde hoy.")
    cur.execute("""
        SELECT v.folio FROM ventas v JOIN v_pendientes p
          ON p.folio=v.folio AND p.rut_cliente=v.rut_cliente
        WHERE v.tipo_documento=33 AND p.folio=%(folio)s
        FOR UPDATE OF v
    """, plan)
    if not cur.fetchone():
        raise ValueError("La factura ya no figura como pendiente de cobro.")
    cur.execute("""
        INSERT INTO caja_plan_cobro(folio, nivel, semana, fecha_cobro)
        VALUES (%(folio)s, %(nivel)s, %(semana)s, %(fecha_cobro)s)
        ON CONFLICT (folio) DO UPDATE SET nivel=EXCLUDED.nivel,
            semana=EXCLUDED.semana, fecha_cobro=EXCLUDED.fecha_cobro
    """, plan)
    return {"mensaje": "Estimación guardada."}


def validar_saldo(params):
    return dict(monto=_entero(params.get("monto"), "El saldo"),
                fecha=_fecha(params.get("fecha"), "Fecha del saldo"))


def guardar_saldo(cur, datos, hoy=None):
    if datos["fecha"] > (hoy or date.today()):
        raise ValueError("La fecha observada del saldo no puede quedar en el futuro.")
    cur.execute("""
        INSERT INTO caja_saldo_observado(id, monto, fecha)
        VALUES (1, %(monto)s, %(fecha)s)
        ON CONFLICT (id) DO UPDATE SET monto=EXCLUDED.monto, fecha=EXCLUDED.fecha
    """, datos)
    return {"mensaje": "Saldo observado guardado."}


def _factura_semanal(factura, inicio, corte):
    fin = inicio + timedelta(days=6)
    vence = factura["fecha"] + timedelta(days=PLAZO_COBRO)
    semana = factura.get("semana")
    plan_vigente = bool(semana and semana >= corte)
    nivel = factura.get("nivel") if plan_vigente else "revisar"
    fecha = factura.get("fecha_cobro") if plan_vigente else None
    estado = "vencida" if vence < inicio else "vence" if vence <= fin else "posterior"
    return {**factura, "vence": vence, "estado": estado, "nivel": nivel,
            "semana": semana if plan_vigente else None, "fecha_cobro": fecha,
            "plan_anterior": bool(semana and semana < corte)}


def _detalle_dias(inicio, hoy, saldo, facturas, pagos):
    fin = inicio + timedelta(days=6)
    primer_dia = max(inicio, hoy)
    dias = []
    for d in range(7):
        fecha = inicio + timedelta(days=d)
        gastos = [p for p in pagos if max(p["fecha"], primer_dia) == fecha]
        cobros = [f for f in facturas if f["nivel"] == "alta" and
                  max(f["fecha_cobro"] or fin, primer_dia) == fecha]
        ing = sum(f["saldo"] for f in cobros)
        egr = sum(p["monto"] for p in gastos)
        if saldo is not None:
            saldo += ing - egr
        dias.append(dict(fecha=fecha, ingresos=ing, egresos=egr, saldo=saldo,
                         pagos=gastos, cobros=cobros))
    return dias


def _semana(inicio, hoy, corte, saldo, base, facturas, pagos):
    fin = inicio + timedelta(days=6)
    fichas = [_factura_semanal(f, inicio, corte) for f in facturas]
    seleccion = [f for f in fichas if f["semana"] == inicio]
    inicio_visible = max(inicio, hoy)
    programados = [p for p in pagos if max(p["fecha"], inicio_visible) <= fin]
    if inicio != corte:
        programados = [p for p in programados if p["fecha"] >= inicio]
    dias = _detalle_dias(inicio, hoy, saldo, seleccion, programados)
    egresos = sum(d["egresos"] for d in dias)
    return dict(inicio=inicio, fin=fin, saldo_inicial=saldo, saldo_final=dias[-1]["saldo"],
                saldo_sin_cobros=None if base is None else base-egresos,
                ingresos=sum(d["ingresos"] for d in dias), egresos=egresos,
                posibles=sum(f["saldo"] for f in seleccion if f["nivel"] == "media"),
                facturas=fichas, dias=dias)


def proyectar(hoy, saldo, facturas, pagos):
    corte = inicio_caja(hoy)
    primera = _semana(corte, hoy, corte, saldo, saldo, facturas, pagos)
    segunda = _semana(corte + timedelta(days=7), hoy, corte, primera["saldo_final"],
                      primera["saldo_sin_cobros"], facturas, pagos)
    return {"hoy": hoy, "semanas": [primera, segunda]}


def _leer_saldo(cur, hoy):
    cur.execute("SELECT monto::bigint AS monto, fecha FROM caja_saldo_observado WHERE id=1")
    manual = cur.fetchone()
    cur.execute("""
        SELECT saldo_diario::bigint AS monto, fecha FROM movimientos_banco
        WHERE saldo_diario IS NOT NULL ORDER BY fecha DESC, id DESC LIMIT 1
    """)
    banco = cur.fetchone()
    if manual and (not banco or manual["fecha"] >= min(banco["fecha"], hoy)):
        return {**manual, "fuente": "Saldo confirmado"}
    return {**banco, "fuente": "Cartola en la base"} if banco else None


def _con_historial(factura, promedios):
    """Agrega cuándo pagaría según su historial, o None si no hay suficiente."""
    dias = promedios.get(factura["rut_cliente"])
    dias = round(dias) if dias is not None else None
    return {**factura, "dias_historial": dias,
            "fecha_historial": factura["fecha"] + timedelta(days=dias) if dias is not None else None}


def _leer_facturas(cur, hoy):
    """Facturas pendientes con su saldo y su historial de pago.

    `conciliaciones` se usa SOLO para restar abonos parciales al saldo. El
    historial de días de pago sale de `ventas.dias_pago` (derivado de
    `fecha_pago`, la fuente de verdad del cobro), igual que en `flujo.py`.
    Hasta el 2026-11-29 salía de `conciliaciones`, que no tiene los pagos
    importados del Excel: 4 clientes con 10 pagos salían "sin historial".
    """
    cur.execute("""
        WITH abonos AS (
            SELECT c.folio_venta, sum(c.monto_aplicado) aplicado
            FROM conciliaciones c GROUP BY c.folio_venta
        )
        SELECT p.folio,p.rut_cliente,p.razon_social cliente,p.fecha,
               (p.total-COALESCE(a.aplicado,0))::bigint saldo,
               c.nivel,c.semana,c.fecha_cobro
        FROM v_pendientes p JOIN ventas v ON v.folio=p.folio AND v.rut_cliente=p.rut_cliente
          AND v.tipo_documento=33
        LEFT JOIN abonos a ON a.folio_venta=p.folio
        LEFT JOIN caja_plan_cobro c ON c.folio=p.folio
        WHERE p.total>COALESCE(a.aplicado,0)
        ORDER BY p.fecha,p.folio
    """)
    facturas = cur.fetchall()
    promedios = flujo.obtener_avg_dias_por_cliente(cur)
    return [_con_historial(f, promedios) for f in facturas]


def _pagos_mensuales(gasto, inicio, fin):
    base = gasto["fecha"]
    meses = {(inicio.year, inicio.month), (fin.year, fin.month)}
    pagos = []
    for anio, mes in sorted(meses):
        dia = min(base.day, monthrange(anio, mes)[1])
        fecha = date(anio, mes, dia)
        if inicio <= fecha <= fin and fecha > base:
            pagos.append({**gasto, "fecha": fecha})
    return pagos


def _leer_pagos(cur, hoy):
    inicio = inicio_caja(hoy)
    fin = inicio + timedelta(days=13)
    revisar = hoy - timedelta(days=DIAS_REVISION_GASTO)
    cur.execute("""
        SELECT descripcion,proveedor,monto::bigint AS monto,fecha_vencimiento AS fecha,
               recurrente,periodicidad
        FROM cuentas_por_pagar
        WHERE pagado IS NOT TRUE AND fecha_vencimiento<=%s ORDER BY fecha_vencimiento,id
    """, (fin,))
    pagos, antiguos = [], []
    for fila in cur.fetchall():
        gasto = dict(fila)
        if gasto["fecha"] < revisar:
            antiguos.append(gasto)
            continue
        pagos.append(gasto)
        if gasto["recurrente"] and gasto["periodicidad"] == "mensual":
            pagos.extend(_pagos_mensuales(gasto, inicio, fin))
    return pagos, antiguos


def leer(cur, hoy=None):
    hoy = hoy or date.today()
    saldo = _leer_saldo(cur, hoy)
    facturas = _leer_facturas(cur, hoy)
    pagos, antiguos = _leer_pagos(cur, hoy)
    resultado = proyectar(hoy, saldo["monto"] if saldo else None, facturas, pagos)
    return {**resultado, "saldo": saldo, "pagos_por_revisar": antiguos}
