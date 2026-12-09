"""Cruza los cargos del banco con las cuentas por pagar.

Es el espejo de `scripts/conciliar_banco.py`, que hace lo mismo con la plata que
entra. Existe porque los pagos que Christian envía no se cruzaban con nada: cada
gasto había que marcarlo pagado a mano. El 2026-12-02 fueron dos; en un mes son
veinte, y los que se olvidan quedan inflando los pagos previstos de la caja.

**El RUT manda sobre el monto, y el nombre no cuenta nunca.** El banco trae el
RUT en la glosa del cargo ("Transf. A 77755083-7 Bucares"), así que cuando el
gasto ya tiene `rut_proveedor` el calce es exacto. Sin RUT se calza por monto y
hay que confirmarlo. Lo que no se hace es parecido de nombre: "Conrado Nelson
Riquelme Gonzalez" no se parece en nada a "Estacionamiento furgón" y resultó ser
el mismo pago — y al revés, dos proveedores con nombres parecidos no son el
mismo. Un falso positivo acá da por pagado un gasto que sigue vivo.

Cada calce confirmado guarda el RUT en el gasto, así que la próxima vez ese
proveedor se reconoce solo.
"""
import re
from datetime import timedelta

# Un gasto se paga días antes de vencer o algunas semanas después. Más lejos de
# eso el monto deja de ser evidencia: con una ventana de 75 días la primera
# simulación (2026-12-02) dio por pagado "TAG y Autopistas" con una
# transferencia a María Soledad y "Estacionamiento furgón" con un retiro del
# propio Christian, solo porque los montos coincidían.
DIAS_ANTES = 20
DIAS_DESPUES = 30
DIAS_HISTORIA = 120          # cargos más viejos que esto ya no se ofrecen
TOLERANCIA = 0               # un gasto se paga por su monto exacto

PATRON_RUT = re.compile(r"TRANSF\.\s*A\s*([\dKk\-]+)", re.I)


def rut_del_cargo(descripcion):
    """El RUT del destinatario, cuando el cargo es una transferencia."""
    hallado = PATRON_RUT.search(descripcion or "")
    if not hallado:
        return None
    s = hallado.group(1).strip().upper().replace(".", "").replace("-", "")
    if not s or not s[:-1].isdigit():
        return None
    return f"{int(s[:-1])}-{s[-1]}"


def _en_ventana(cargo, gasto):
    desde = gasto["fecha_vencimiento"] - timedelta(days=DIAS_ANTES)
    hasta = gasto["fecha_vencimiento"] + timedelta(days=DIAS_DESPUES)
    return desde <= cargo["fecha"] <= hasta


def _candidatos(cargo, gastos, tomados):
    """Gastos que este cargo podría estar pagando, del más fuerte al más débil."""
    rut = rut_del_cargo(cargo["descripcion"])
    abiertos = [g for g in gastos if g["id"] not in tomados and _en_ventana(cargo, g)]
    mismo_monto = [g for g in abiertos
                   if abs(int(g["monto"]) - int(cargo["monto_cargo"])) <= TOLERANCIA]
    if rut:
        por_rut = [g for g in mismo_monto if g.get("rut_proveedor") == rut]
        if por_rut:
            return por_rut, "rut_y_monto"
    return (mismo_monto, "solo_monto") if mismo_monto else ([], None)


def _distancia(cargo, gasto):
    """Días entre el día en que salió la plata y el vencimiento del gasto."""
    return abs((cargo["fecha"] - gasto["fecha_vencimiento"]).days)


def _fuerza(par):
    """Orden de las parejas: primero la más fuerte, después la más cercana.

    A igualdad se ordena por vencimiento, gasto, fecha y cargo, para que la
    respuesta no dependa del orden en que vinieron las filas de la base.
    """
    cargo, gasto, metodo, _ = par
    return (0 if metodo == "rut_y_monto" else 1,
            _distancia(cargo, gasto),
            gasto["fecha_vencimiento"], gasto["id"],
            cargo["fecha"], cargo["id"])


def analizar(cargos, gastos):
    """Devuelve (calces, revisar, sin_calce).

    - `calces`: el gasto ya tenía guardado ese RUT y el monto es el mismo. Es
      el único caso que se aplica solo.
    - `revisar`: todo lo demás que calza por monto. Se propone el gasto más
      cercano al vencimiento, pero lo confirma una persona.
    - `sin_calce`: cargos que no corresponden a ninguna cuenta por pagar. Es lo
      normal: casi todos los cargos son compras del día a día.

    **Calzar solo por monto nunca es "sin duda".** La primera simulación
    (2026-12-02) proponía con total confianza dos pagos equivocados, cada uno
    con el monto exacto de un gasto que no tenía nada que ver. Mientras el gasto
    no tenga RUT, la coincidencia de monto es una pista, no una prueba — y el
    RUT se llena justamente con cada calce que Christian confirma.

    **Cuando dos cargos compiten por el mismo gasto gana el más cercano al
    vencimiento, no el más antiguo.** Se arman todas las parejas posibles y se
    reparten de la más fuerte a la más débil, en vez de recorrer los cargos por
    fecha y que el primero se lleve lo que encuentre. Lo arregló el caso de la
    contadora (2026-12-08): el gasto "Contadora" de $50.000 vencía el 5-dic y
    había dos cargos de ese monto, uno del 30-nov a la cuenta del propio
    Christian y el del 7-dic a la contadora. El viejo llegaba primero, se
    quedaba con el gasto, y el verdadero no alcanzaba a aparecer ni como
    alternativa — aunque caía más cerca del vencimiento (4 días contra 5).
    """
    pares = []
    for cargo in cargos:
        candidatos, metodo = _candidatos(cargo, gastos, tomados=set())
        for gasto in candidatos:
            pares.append((cargo, gasto, metodo, candidatos))

    calces, revisar = [], []
    gastos_tomados, cargos_tomados = set(), set()
    for cargo, gasto, metodo, candidatos in sorted(pares, key=_fuerza):
        if gasto["id"] in gastos_tomados or cargo["id"] in cargos_tomados:
            continue
        gastos_tomados.add(gasto["id"])
        cargos_tomados.add(cargo["id"])
        fila = dict(cargo=cargo, gasto=gasto, metodo=metodo,
                    rut=rut_del_cargo(cargo["descripcion"]),
                    opciones=[g["id"] for g in candidatos])
        seguro = metodo == "rut_y_monto" and len(candidatos) == 1
        (calces if seguro else revisar).append(fila)

    asignados = {f["cargo"]["id"] for f in calces + revisar}
    sin_calce = [c for c in sorted(cargos, key=lambda c: (c["fecha"], c["id"]))
                 if c["id"] not in asignados]
    orden = lambda f: (f["cargo"]["fecha"], f["cargo"]["id"])
    return sorted(calces, key=orden), sorted(revisar, key=orden), sin_calce


# --------------------------------------------------------------------------- #
# Lectura y escritura
# --------------------------------------------------------------------------- #

def leer_gastos(cur):
    """Cuentas por pagar que siguen abiertas."""
    cur.execute("""
        SELECT id, descripcion, proveedor, monto::bigint AS monto,
               fecha_vencimiento, rut_proveedor
        FROM cuentas_por_pagar
        WHERE pagado IS NOT TRUE AND fecha_vencimiento IS NOT NULL
        ORDER BY fecha_vencimiento, id
    """)
    return [dict(f) for f in cur.fetchall()]


def leer_cargos(cur, hoy, dias=DIAS_HISTORIA):
    """Cargos del banco que todavía no se asignaron a ningún gasto."""
    cur.execute("""
        SELECT m.id, m.fecha, m.descripcion, m.monto_cargo::bigint AS monto_cargo
        FROM movimientos_banco m
        WHERE m.monto_cargo > 0 AND m.fecha >= %s
          AND NOT EXISTS (SELECT 1 FROM cuentas_por_pagar g
                          WHERE g.movimiento_banco_id = m.id)
        ORDER BY m.fecha, m.id
    """, (hoy - timedelta(days=dias),))
    return [dict(f) for f in cur.fetchall()]


def aplicar(cur, calces):
    """Marca cada gasto como pagado y guarda de qué cargo salió.

    Guarda también el RUT cuando el cargo lo traía: es lo que hace que la
    próxima vez ese proveedor calce exacto en vez de por monto.
    """
    for fila in calces:
        cur.execute("""
            UPDATE cuentas_por_pagar
            SET pagado = TRUE, fecha_pago = %s, movimiento_banco_id = %s,
                rut_proveedor = COALESCE(rut_proveedor, %s)
            WHERE id = %s AND pagado IS NOT TRUE
        """, (fila["cargo"]["fecha"], fila["cargo"]["id"], fila["rut"],
              fila["gasto"]["id"]))
        cur.execute("UPDATE movimientos_banco SET conciliado = TRUE WHERE id = %s",
                    (fila["cargo"]["id"],))
    return len(calces)
