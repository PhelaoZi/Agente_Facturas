"""Crea el catálogo local de cotizaciones, sus versiones y sus fuentes."""

from contextlib import closing

from app.dashboard import get_conn

DDL = """
CREATE TABLE IF NOT EXISTS cotizaciones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    proveedor text NOT NULL,
    folio text NOT NULL,
    huella_version text NOT NULL UNIQUE,
    fecha_emision date,
    fecha_recepcion date,
    fecha_vencimiento date,
    vigencia_dias integer CHECK (vigencia_dias > 0),
    vigencia_texto text,
    moneda text NOT NULL,
    neto numeric,
    iva numeric,
    total numeric,
    detalle_pendiente boolean NOT NULL,
    creado timestamptz NOT NULL DEFAULT now(),
    CHECK (fecha_emision IS NOT NULL OR fecha_recepcion IS NOT NULL)
);
ALTER TABLE cotizaciones ADD COLUMN IF NOT EXISTS vigencia_texto text;
CREATE INDEX IF NOT EXISTS cotizaciones_fecha_idx
    ON cotizaciones (COALESCE(fecha_emision, fecha_recepcion) DESC, id DESC);
CREATE INDEX IF NOT EXISTS cotizaciones_folio_idx ON cotizaciones (proveedor, folio);

CREATE TABLE IF NOT EXISTS cotizacion_lineas (
    cotizacion_id bigint NOT NULL REFERENCES cotizaciones(id) ON DELETE CASCADE,
    posicion integer NOT NULL,
    descripcion text NOT NULL,
    sku text,
    unidad text NOT NULL,
    cantidad numeric,
    peso_presentacion_kg numeric,
    precio_unitario numeric,
    importe numeric,
    descuento numeric,
    descuento_tipo text,
    moneda_original text,
    precio_original numeric,
    tipo_cambio numeric,
    alternativa boolean NOT NULL DEFAULT false,
    PRIMARY KEY (cotizacion_id, posicion)
);

CREATE TABLE IF NOT EXISTS cotizacion_fuentes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cotizacion_id bigint NOT NULL REFERENCES cotizaciones(id) ON DELETE CASCADE,
    clave text NOT NULL UNIQUE,
    tipo text NOT NULL CHECK (tipo IN ('pdf', 'adjunto', 'correo')),
    titulo text NOT NULL,
    fecha_recepcion date,
    vencimiento_informado date,
    gmail_id text,
    sha256 text,
    pdf bytea,
    CHECK (pdf IS NULL OR sha256 IS NOT NULL),
    CHECK (gmail_id IS NOT NULL OR pdf IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS cotizacion_fuentes_pdf_idx
    ON cotizacion_fuentes (sha256) WHERE pdf IS NOT NULL;
CREATE INDEX IF NOT EXISTS cotizacion_fuentes_version_idx ON cotizacion_fuentes (cotizacion_id);
"""


def main():
    with closing(get_conn()) as conn, conn, conn.cursor() as cur:
        cur.execute(DDL)
    print("Tablas locales de cotizaciones listas.")


if __name__ == "__main__":
    main()
