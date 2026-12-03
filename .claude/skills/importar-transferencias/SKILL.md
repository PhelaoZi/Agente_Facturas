---
name: importar-transferencias
description: >
  Importa el archivo Excel de transferencias recibidas del Itau Empresas a PostgreSQL.
  Usar cuando el usuario quiera cargar el Excel del banco, sincronizar transferencias,
  importar pagos recibidos, o actualizar los movimientos bancarios.
  Ejemplos: "importa el Excel del banco", "carga las transferencias", "hay pagos nuevos en el banco".
context: fork
disable-model-invocation: true
allowed-tools: Bash(python *)
---

# Importar Transferencias — Zigurat ERP

Importa a PostgreSQL los Excel de transferencias recibidas del Itaú desde
`banco-itau/recibidas/`. Si la carpeta está vacía, busca en `transferencias/`.

## Reglas

- NUNCA pedir confirmacion antes de ejecutar
- NUNCA continuar si el script falla
- Guarda las planillas recibidas en `banco-itau/recibidas/`

## Paso 1 — Verificar que existe el Excel

```bash
python -c "from scripts.import_transferencias import encontrar_excels; print(*encontrar_excels(), sep='\n')"
```

Si falla: reportar error y detener.

## Paso 2 — Importar

```bash
python scripts/import_transferencias.py
```

Si falla: reportar error y detener.

## Paso 3 — Resumen

Mostrar al usuario el resultado del paso 2:
- Transferencias importadas
- Transferencias ya existian (omitidas)
- Sugerir ejecutar `/conciliar-banco` como siguiente paso
