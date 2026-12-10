"""Los datos de la cobranza de la semana, en tres cortes distintos.

Christian prepara la cobranza; su socio la hace, por WhatsApp y un día a la
semana. Por eso lo que se cobra y lo que solo se mira son listas separadas:

1. `cobro`   — lo único que se trabaja el lunes: facturas que YA pasaron los
   30 días de plazo comercial. Agrupadas por cliente, porque el socio manda un
   mensaje por cliente con sus PDF adjuntos, no uno por factura.
2. `cartera` — todas las pendientes, ordenadas por cuánto se pasó cada cliente
   de SU propio ritmo de pago, que no es lo mismo que el plazo.
3. `semanas` — cuánto debería entrar en cada una de las próximas cuatro,
   según lo que tarda cada cliente.

El plazo y el ritmo se separan a propósito: Brothers paga a 33 días, así que a
los 31 no está atrasado aunque haya cruzado el plazo; Ébano paga a 12, así que
a los 31 lleva tres semanas de más. La lista del lunes usa el plazo, que es lo
acordado y lo que se puede reclamar; la cartera usa el ritmo, que es lo que de
verdad anticipa el problema.
"""
import re
from collections import defaultdict
from datetime import date, timedelta

from app.negocio import flujo

PLAZO_COBRO = 30
SEMANAS_PROYECTADAS = 4

COMANDO_POR_COBRAR = "python -m scripts.por_cobrar"


def es_pregunta_de_cobranza(sql):
    """¿Este SQL está preguntando cuánto le deben a Zigurat?

    Lo usan los dos frenos que impiden contestarla con SQL escrito al vuelo: el
    hook de Claude Code (`.claude/hooks/check_cobranza_con_comando.py`) y el SQL
    libre del chat del dashboard. Vive acá, con el criterio que protege, para
    que no haya dos definiciones que se puedan separar.

    Reconoce solo la combinación que es casi siempre esa pregunta: consulta
    sobre `ventas`, filtrando las no pagadas, **y además** sumando. El detalle
    de facturas pendientes —lo que más se consulta— pasa sin ruido, porque un
    freno que molesta termina apagado.
    """
    s = re.sub(r"\s+", " ", (sql or "").lower())
    return ("ventas" in s
            and re.search(r"fecha_pago\s+is\s+null", s) is not None
            and re.search(r"sum\s*\(", s) is not None)


def _ficha_factura(fila, hoy):
    vence = fila["fecha"] + timedelta(days=PLAZO_COBRO)
    return dict(folio=fila["folio"], fecha=fila["fecha"].isoformat(),
                monto=fila["total"], vence=vence.isoformat(),
                dias=(hoy - fila["fecha"]).days,
                atraso=(hoy - vence).days)      # negativo = todavía en plazo


def _leer(cur, hoy):
    """Pendientes agrupadas por cliente, con el ritmo de pago de cada uno."""
    promedios = flujo.obtener_avg_dias_por_cliente(cur)
    cur.execute("""
        SELECT v.folio, v.fecha, v.rut_cliente, c.razon_social,
               COALESCE(v.monto_total_ajustado, v.monto_total)::bigint AS total,
               COALESCE(c.estado, 'activo') AS estado
        FROM ventas v JOIN clientes c ON c.rut_cliente = v.rut_cliente
        WHERE v.tipo_documento = 33 AND v.fecha_pago IS NULL
          AND COALESCE(v.monto_total_ajustado, v.monto_total) > 0
        ORDER BY v.fecha, v.folio
    """)
    clientes = {}
    for fila in cur.fetchall():
        ritmo = promedios.get(fila["rut_cliente"])
        c = clientes.setdefault(fila["rut_cliente"], dict(
            rut=fila["rut_cliente"], nombre=fila["razon_social"],
            estado=fila["estado"], ritmo=round(ritmo) if ritmo is not None else None,
            facturas=[], total=0))
        c["facturas"].append(_ficha_factura(fila, hoy))
        c["total"] += fila["total"]
    return list(clientes.values())


def _lista_de_cobro(activos):
    """Por cliente, solo sus facturas vencidas. Lo más atrasado primero."""
    cobro = []
    for c in activos:
        vencidas = [f for f in c["facturas"] if f["atraso"] > 0]
        if vencidas:
            cobro.append({**c, "facturas": vencidas,
                          "total": sum(f["monto"] for f in vencidas),
                          "atraso_max": max(f["atraso"] for f in vencidas)})
    return sorted(cobro, key=lambda c: -c["atraso_max"])


def _ordenar_cartera(activos):
    """Del que más se pasó de su propio ritmo al que menos."""
    for c in activos:
        c["dias_max"] = max(f["dias"] for f in c["facturas"])
        c["exceso"] = c["dias_max"] - c["ritmo"] if c["ritmo"] else None
        c["en_cobro"] = any(f["atraso"] > 0 for f in c["facturas"])
    return sorted(activos, key=lambda c: (
        -(c["exceso"] if c["exceso"] is not None else -999), -c["dias_max"]))


def _proyectar(activos, hoy, lunes):
    """Reparte cada factura en la semana en que ese cliente suele pagar.

    Sin historial se usa el plazo comercial, que es lo único acordado con ese
    cliente. Lo que ya pasó su fecha estimada se arrastra a la semana en curso
    en vez de desaparecer del cuadro.
    """
    cubos = [dict(inicio=(lunes + timedelta(days=7 * i)).isoformat(),
                  monto=0, atrasado=0, n=0) for i in range(SEMANAS_PROYECTADAS)]
    mas_alla = dict(monto=0, n=0)
    for c in activos:
        dias = c["ritmo"] if c["ritmo"] is not None else PLAZO_COBRO
        for f in c["facturas"]:
            esperado = date.fromisoformat(f["fecha"]) + timedelta(days=dias)
            tarde = esperado < hoy
            indice = (max(esperado, hoy) - lunes).days // 7
            if indice >= SEMANAS_PROYECTADAS:
                mas_alla["monto"] += f["monto"]
                mas_alla["n"] += 1
                continue
            cubos[indice]["monto"] += f["monto"]
            cubos[indice]["n"] += 1
            if tarde:
                cubos[indice]["atrasado"] += f["monto"]
    return cubos, mas_alla


def armar(cur, hoy=None, carpeta_pdf=""):
    """Todo lo que necesita la página de cobranza, en un solo dict."""
    hoy = hoy or date.today()
    lunes = hoy - timedelta(days=hoy.weekday())
    clientes = _leer(cur, hoy)
    activos = [c for c in clientes if c["estado"] != "incobrable"]
    incobrables = [c for c in clientes if c["estado"] == "incobrable"]
    cobro = _lista_de_cobro(activos)
    cartera = _ordenar_cartera(activos)
    semanas, mas_alla = _proyectar(activos, hoy, lunes)
    return dict(
        hoy=hoy.isoformat(), lunes=lunes.isoformat(), plazo=PLAZO_COBRO,
        carpeta_pdf=carpeta_pdf,
        cobro=cobro, cobro_total=sum(c["total"] for c in cobro),
        cobro_facturas=sum(len(c["facturas"]) for c in cobro),
        cartera=cartera, cartera_total=sum(c["total"] for c in cartera),
        cartera_facturas=sum(len(c["facturas"]) for c in cartera),
        semanas=semanas, mas_alla=mas_alla,
        incobrables=sorted(incobrables, key=lambda c: -c["total"]),
        incobrable_total=sum(c["total"] for c in incobrables),
        incobrable_facturas=sum(len(c["facturas"]) for c in incobrables),
    )
