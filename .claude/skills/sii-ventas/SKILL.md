---
name: sii-ventas
description: >-
  Compara los DTE de venta emitidos en el SII con PostgreSQL de Zigurat, descarga
  los XML faltantes y los valida e importa en Agente Facturas. Usar para revisar
  o actualizar ventas desde el SII, incluidas las notas de crédito emitidas.
---

# Actualizar ventas de Zigurat desde el SII

Cruza el listado de documentos emitidos de **Elaboradora y Comercializadora Vintage SpA (76.308.012-9)** con la base local de Agente Facturas. Las facturas electrónicas son tipo **33** y las notas de crédito electrónicas son tipo **61**. Para una actualización de ventas, revisa ambos tipos por separado. Si Christian pide expresamente solo facturas, trabaja el 33 y deja indicado que las notas de crédito quedaron fuera del alcance.

Trabaja desde la raíz del proyecto. Usa un navegador autorizado con la sesión de Christian y una consulta de solo lectura a PostgreSQL. Puedes usar el MCP `postgres` si está disponible o el acceso local de solo lectura configurado en el proyecto. La carga se hace por el importador local o el pipeline validado. Si el usuario solo pidió revisar o descargar, detente al completar ese alcance. Consulta y descarga desde el SII sin emitir, enviar, anular ni cambiar documentos. Si el portal pide iniciar sesión, certificado o resolver un CAPTCHA, entrega el control a Christian. El flujo usa los XML originales y las credenciales configuradas localmente. Mantén ambos fuera de git y del resumen.

## 1. Determinar el rango y detectar faltantes

Consulta qué está cargado para cada tipo antes de seleccionar fechas en el SII.

```sql
SELECT tipo_documento, COUNT(*) AS documentos, MAX(fecha) AS ultima_emision
FROM ventas
WHERE tipo_documento IN (33, 61)
GROUP BY tipo_documento;
```

- Si Christian pidió un rango, coteja el rango completo. Para una actualización sin rango, revisa cada tipo desde siete días antes de su última emisión cargada hasta hoy en Chile. Incluye cualquier período anterior con faltantes conocidos o señalado por Christian. Si un tipo aún no tiene registros y no hay fecha inicial conocida, pide el inicio para ese tipo y avanza con el otro. Indica qué fechas cubriste en cada caso.
- Obtén de `ventas` las claves `(tipo_documento, folio)` del rango por revisar y el detalle de los folios del SII que no coincidan, incluso si en la base aparecen con otra fecha. Usa la fecha máxima como punto de partida. Un folio ausente dentro de una secuencia numérica solo es un indicio hasta comprobarlo en el SII.
- Obtén el listado del SII con el primer paso de la sección siguiente. Compara sus claves con la base y después busca los faltantes en `facturas-ventas/`, `Notas de Credito/` y `dte-archivo/`. Reutiliza los XML originales locales que compruebes que corresponden. Selecciona para descarga los lotes que todavía contengan documentos faltantes sin XML local.
- Si falla la lectura de PostgreSQL, conserva lo comprobado y completa el inventario del SII si tienes un rango conocido. Deja el cruce pendiente y pausa las descargas por diferencia y la carga hasta poder consultar la base.

## 2. Consultar y descargar los XML

En Chrome, usa la pestaña del SII que dejó Christian abierta. Verifica la empresa y entra en **Sistema de facturación gratuito del SII → Historial de DTE y respuesta a documentos recibidos → Ver documentos emitidos**. Si el navegador no puede acceder, conserva el avance de la comparación local y pide a Christian solo las descargas que pueda identificar o que vuelva a abrir la sesión. [Ruta oficial del SII](https://www.sii.cl/preguntas_frecuentes/factura_electronica/001_003_6423.htm)

1. Abre **Selección de documentos**. Ingresa **Fecha desde** y **Fecha hasta**, de lunes a domingo con ambos días incluidos, recortando la semana a los límites del rango. Selecciona **Factura Electrónica** o **Nota de Crédito Electrónica**, según el tipo que estés revisando, y pulsa **Buscar Documentos**. Lee el total y recorre todas las páginas. Registra folio, fecha y situación de cada documento. Si una situación impide verificar que el documento corresponde a una emisión del alcance, déjalo como excepción hasta aclararlo.
2. En cada filtro que todavía requiera descarga, limita **Archivo Respaldo** a **20 documentos del SII por archivo**. Si una semana supera 20, divídela en fechas consecutivas sin solaparlas y cuenta nuevamente cada tramo. Si un solo día supera 20, usa el filtro **Folio documento** para bajar los faltantes de forma individual. Si el respaldo por lote no está disponible, usa **Obtener Envío** del documento como alternativa individual y conserva el XML. [Descarga individual documentada por el SII](https://www.sii.cl/destacados/factura_electronica/guias_ayuda/reenvio_doc_electronicos.htm)
3. Comprueba que cada descarga terminó. Verifica que el archivo contiene DTE, que cada documento tiene `RUTEmisor` igual al RUT de Zigurat normalizado, `TipoDTE` igual al filtro y que los folios y fechas coinciden con el listado que corresponde al archivo. Usa las etiquetas dentro de cada documento, no el nombre del archivo ni la carátula del envío. Los folios que ya estaban cargados pueden venir en el mismo respaldo semanal. Una página HTML guardada con extensión `.xml`, un archivo mezclado con compras o un respaldo incompleto queda fuera de la carga hasta recuperar el XML válido.

## 3. Validar y cargar en PostgreSQL local

Carga primero las facturas tipo 33 y después las notas tipo 61. Usa uno de estos caminos.

- **Agente Facturas → Importar DTE.** Selecciona únicamente los XML comprobados del lote. La app analiza, valida, carga y archiva cada archivo. Revisa el resultado por archivo. El límite de la app es de 20 archivos por envío. El límite del SII es de 20 documentos por respaldo.
- **Consola.** Guarda los originales en `facturas-ventas/` o `Notas de Credito/`, según el tipo, conservando el contenido y evitando pisar archivos existentes. Para cada archivo, corre estos comandos desde la raíz. Comprueba que cada comando terminó correctamente antes de correr el siguiente.

  ```powershell
  python -X utf8 scripts/parse_dte.py "facturas-ventas/archivo.xml"
  python -X utf8 scripts/validate_changes.py changes.json
  python -X utf8 scripts/sync_db.py changes.json
  ```

  Para una nota de crédito usa `"Notas de Credito/archivo.xml"` en el primer comando. El pipeline comparte `changes.json` y `.changes_validated`, así que procesa un archivo a la vez y evita otras cargas por consola en paralelo. Si el análisis o la validación falla, conserva el XML y el error y continúa con los archivos independientes. Usa el pipeline validado para todas las escrituras.

El importador omite claves `(tipo_documento, folio)` que ya están en la base. Si una clave existente discrepa en fecha o monto original, revisa la diferencia y repórtala sin sobreescribir el registro. El pipeline aplica las notas de crédito a las facturas que referencian, incluso si la factura pertenece a un período anterior. Si falta la factura referenciada, verifica si su XML está disponible dentro del alcance. Si sigue pendiente, reporta el folio de la nota y el de la factura afectada.

## 4. Verificar y reportar

- Vuelve a consultar `ventas` en modo lectura. Cruza todas las claves del listado SII con la base y confirma los documentos nuevos y los que ya estaban. Un archivo descargado o un comando exitoso no sustituyen esta comprobación.
- Para las notas nuevas, verifica `folio_referencia` y `tipo_documento_referencia`. Revisa el `monto_total_ajustado` de la factura contra su `monto_total` original y las notas de crédito que aplican. Al informar ventas, evita descontar una segunda vez las notas de crédito que ya quedaron reflejadas en el total ajustado.
- Entrega por tipo el rango revisado, cuántos documentos viste en el SII, cuántos ya estaban, cuántos cargaste y cuáles siguen pendientes con su motivo. Informa si algún rango, descarga, ajuste o referencia quedó sin verificar. Declara que el rango quedó al día únicamente si confirmaste todos sus folios y ajustes.
