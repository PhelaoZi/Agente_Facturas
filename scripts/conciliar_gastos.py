#!/usr/bin/env python3
"""
conciliar_gastos.py - Zigurat ERP

Cruza los cargos del banco con las cuentas por pagar y marca pagados los que
calzan. Es el espejo de `conciliar_banco.py`, que hace lo mismo con la plata
que entra.

    python scripts/conciliar_gastos.py --simular   # mira, no escribe
    python scripts/conciliar_gastos.py             # pregunta antes de escribir
    python scripts/conciliar_gastos.py --auto      # aplica sin preguntar

POR QUE
-------
Los pagos enviados no se cruzaban con nada: cada gasto había que marcarlo a
mano. Un gasto que se paga y nadie marca queda inflando los pagos previstos de
la sección Caja, que es con lo que Christian decide si alcanza la plata.

La regla está en `app/negocio/conciliacion_gastos.py`: el RUT manda sobre el
monto y el nombre no cuenta nunca.
"""
import argparse
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.dashboard import get_conn  # noqa: E402
from app.negocio import conciliacion_gastos as cg  # noqa: E402


def _pesos(n):
    return "$" + f"{int(n):,}".replace(",", ".")


def _linea(fila, marca=""):
    c, g = fila["cargo"], fila["gasto"]
    print(f"  {marca}{c['fecha']}  {_pesos(c['monto_cargo']):>12}  "
          f"{c['descripcion'][:34]:34s}")
    print(f"       -> gasto {g['id']}: {g['descripcion'][:46]}")
    print(f"          vencía {g['fecha_vencimiento']} · calce por "
          f"{'RUT y monto' if fila['metodo'] == 'rut_y_monto' else 'monto'}"
          + (f" · RUT {fila['rut']}" if fila["rut"] else " · sin RUT en la glosa"))


def confirmar(cuantos):
    print(f"\n  Se van a marcar {cuantos} gasto(s) como pagados.")
    try:
        return input("  ¿Confirmas? (s/N): ").strip().lower() in ("s", "si", "sí")
    except EOFError:
        print("  Sin respuesta: no se escribió nada. Usa --auto para aplicar.")
        return False


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--simular", action="store_true", help="solo mostrar")
    p.add_argument("--auto", action="store_true", help="aplicar sin preguntar")
    p.add_argument("--confirmar", default="",
                   help="ids de gasto de la lista 'los confirmas tú', separados "
                        "por coma (ej: --confirmar 36,37)")
    p.add_argument("--dias", type=int, default=cg.DIAS_HISTORIA,
                   help="cuántos días de cargos mirar hacia atrás")
    args = p.parse_args()
    confirmados = {int(x) for x in args.confirmar.replace(" ", "").split(",") if x}

    hoy = date.today()
    with closing(get_conn()) as conn:
        with conn.cursor() as cur:
            gastos = cg.leer_gastos(cur)
            cargos = cg.leer_cargos(cur, hoy, args.dias)
        print("=" * 70)
        print(f"CONCILIAR GASTOS · {len(cargos)} cargos de los últimos "
              f"{args.dias} días · {len(gastos)} cuentas por pagar abiertas")
        print("=" * 70)

        calces, revisar, sin_calce = cg.analizar(cargos, gastos)

        if calces:
            print(f"\nEL RUT YA ESTABA GUARDADO Y EL MONTO CALZA ({len(calces)})")
            print("-" * 70)
            for fila in calces:
                _linea(fila)
        if revisar:
            print(f"\nCALZAN POR MONTO — los confirmas tú ({len(revisar)})")
            print("-" * 70)
            print("  El gasto todavía no tiene RUT guardado, así que el monto es")
            print("  una pista y no una prueba. Al confirmarlo queda aprendido.\n")
            for fila in revisar:
                _linea(fila, "[?] ")
                if len(fila["opciones"]) > 1:
                    print(f"          ojo: mismo monto en los gastos {fila['opciones']}")
        if not calces and not revisar:
            print("\n  Ningún cargo calza con una cuenta por pagar abierta.")
            print(f"  ({len(sin_calce)} cargos son compras del día a día, no cuentas.)")
            return 0

        print(f"\n  Cargos que no son cuentas por pagar: {len(sin_calce)}")

        # Lo que calza por monto se aplica SOLO si alguien nombra ese gasto, y
        # solo si el programa lo propuso en esta misma corrida: así --confirmar
        # no sirve para marcar pagado cualquier gasto a mano.
        aceptados = [f for f in revisar if f["gasto"]["id"] in confirmados]
        ignorados = confirmados - {f["gasto"]["id"] for f in aceptados}
        if ignorados:
            print(f"\n  No propuse nada para los gastos {sorted(ignorados)}: "
                  "no se tocan.")
        por_aplicar = calces + aceptados

        if args.simular:
            print("\n[SIMULACIÓN] No se escribió nada. Quita --simular para aplicar.")
            return 0
        if not por_aplicar:
            print("\n  Nada que aplicar. Lo de arriba espera que lo confirmes:")
            print("  python scripts/conciliar_gastos.py --confirmar "
                  + ",".join(str(f["gasto"]["id"]) for f in revisar[:3]))
            return 0
        if not args.auto and not confirmar(len(por_aplicar)):
            return 0
        with conn, conn.cursor() as cur:
            hechos = cg.aplicar(cur, por_aplicar)
        print(f"\n  Gastos marcados como pagados: {hechos}")
        quedan = len(revisar) - len(aceptados)
        if quedan:
            print(f"  Quedaron {quedan} esperando que los confirmes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
