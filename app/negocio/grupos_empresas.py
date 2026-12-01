# -*- coding: utf-8 -*-
"""Grupos de empresas: RUTs distintos que se pagan facturas entre sí.

Un cliente puede facturarse con un RUT y pagar con otro cuando las dos empresas
son del mismo dueño. El conciliador exigía `rut_emisor == rut_cliente`, así que
esos pagos no calzaban con nada y la factura quedaba figurando como deuda aunque
estuviera cobrada.

**El grupo se declara acá a mano y nunca se deduce.** Dos razones sociales
parecidas no son el mismo grupo: "Inversiones Gastronómicas" hay varias en Chile
y ninguna relación entre ellas. Un falso positivo acá marca como pagada una
factura que nadie pagó, que es el error más caro que puede cometer este módulo.
Para agregar un grupo hace falta que Christian lo confirme, igual que se
confirmaron los dos de abajo.

Evidencia del único grupo conocido (revisión del 2026-11-30): en todo 2026 el
grupo emitió 7 facturas de $310.000/$310.002 y recibió exactamente 7
transferencias de esos montos, pero A&C emitió 5 y transfirió 3, mientras
Inversiones emitió 2 y transfirió 4. Los pagos se cruzan.
"""

# nombre del grupo -> RUTs que lo componen (formato canónico, con guión)
GRUPOS = {
    # "Santa Cebada" es como Christian le llama al grupo; las dos empresas
    # operan los mismos locales y se pagan facturas cruzadas.
    "Santa Cebada": ("76364354-9", "76701686-7"),
}


def _indice():
    """RUT -> nombre del grupo. Se arma al vuelo: GRUPOS tiene 2 filas."""
    return {rut: nombre for nombre, ruts in GRUPOS.items() for rut in ruts}


def grupo_de(rut):
    """Nombre del grupo al que pertenece el RUT, o None si no está declarado."""
    if not rut:
        return None
    return _indice().get(str(rut).strip().upper())


def ruts_hermanos(rut):
    """Otros RUTs del mismo grupo, sin el propio. Tupla vacía si no hay grupo.

    El orden es el de GRUPOS para que el conciliador sea determinista: con dos
    abonos iguales el mismo día, el resultado no puede depender del orden en que
    Python recorra un set.
    """
    nombre = grupo_de(rut)
    if nombre is None:
        return ()
    propio = str(rut).strip().upper()
    return tuple(r for r in GRUPOS[nombre] if r != propio)
