# tests/test_briefing_render.py
from datetime import date
from app.briefing import render


def _brief_ejemplo():
    return {
        "umbral_vencidas": 30,
        "umbral_reciente": 7,
        "umbral_inactivos": 60,
        "cobranza": {
            "total": 200000,
            "n_facturas": 4,
            "buckets": {"al_dia": 20000, "d1_30": 100000, "d31_60": 50000, "d60_mas": 30000},
        },
        "top_deudores": [{"cliente": "Bar Uno", "deuda": 500000, "n": 3}],
        "vencidas": [{"folio": 1234, "cliente": "Bar Uno", "total": 80000, "dias": 78}],
        "cobrado_reciente": {"n": 2, "total": 100000, "facturas": []},
        "ventas_periodo": {"n": 5, "total": 350000},
        "inactivos": [{"cliente": "Bar Frio", "ultima_venta": "2026-03-01", "dias": 109}],
    }


def test_render_incluye_titulo_con_fecha():
    md = render.render_markdown(_brief_ejemplo(), hoy=date(2026, 6, 18))
    assert "# Brief diario Zigurat — 18/06/2026" in md


def test_render_formatea_pesos_chilenos():
    md = render.render_markdown(_brief_ejemplo(), hoy=date(2026, 6, 18))
    assert "$200.000" in md   # deuda total
    assert "$500.000" in md   # top deudor
    assert "Bar Uno" in md
    assert "Bar Frio" in md


def test_render_sin_deuda_muestra_mensaje_amable():
    brief = _brief_ejemplo()
    brief["top_deudores"] = []
    brief["vencidas"] = []
    md = render.render_markdown(brief, hoy=date(2026, 6, 18))
    assert "Sin deuda pendiente" in md
    assert "Ninguna factura vencida" in md


# ─── Semáforo de salud ────────────────────────────────────────────────────────

def test_la_salud_va_al_inicio_con_su_icono():
    brief = _brief_ejemplo()
    brief["salud"] = [
        {"nombre": "Backup BD", "nivel": "ok", "detalle": "último 2026-11-28 22:00"},
        {"nombre": "Nube (teléfono)", "nivel": "falla", "detalle": "sin sync desde 2026-09-09"},
    ]
    md = render.render_markdown(brief, hoy=date(2026, 11, 29))

    assert md.index("## Salud del sistema") < md.index("## Cobranza")
    assert "- ✅ **Backup BD:** último 2026-11-28 22:00" in md
    assert "- ❌ **Nube (teléfono):** sin sync desde 2026-09-09" in md


def test_un_brief_sin_salud_se_renderiza_igual():
    md = render.render_markdown(_brief_ejemplo(), hoy=date(2026, 11, 29))
    assert "Salud del sistema" not in md


# ─── Margen por formato ───────────────────────────────────────────────────────

def _margenes_ejemplo():
    return {
        "filas": [
            {"cerveza": "Scotch Ale", "formato": "Barril 30L acero",
             "costo_comparable": 40777, "precio_venta": 55370,
             "margen": 14593, "margen_pct": 26.4},
            {"cerveza": "Cream Ale", "formato": "Barril 30L acero",
             "costo_comparable": 37982, "precio_venta": 55370,
             "margen": 17388, "margen_pct": 31.4},
        ],
        "sin_precio": [
            {"cerveza": "Witbier", "formato": "Lata 470ml", "costo": 1445},
        ],
    }


def test_render_margenes_pone_el_mas_flaco_primero():
    brief = _brief_ejemplo()
    brief["margenes"] = _margenes_ejemplo()
    md = render.render_markdown(brief, hoy=date(2026, 12, 7))
    assert "Margen por formato" in md
    assert md.index("Scotch Ale Barril") < md.index("Cream Ale Barril")
    assert "26.4%" in md and "$14.593" in md


def test_render_margenes_avisa_el_sku_sin_precio():
    brief = _brief_ejemplo()
    brief["margenes"] = _margenes_ejemplo()
    md = render.render_markdown(brief, hoy=date(2026, 12, 7))
    assert "Witbier Lata 470ml" in md
    assert "todavía no tiene precio" in md
    assert "$1.445" in md


def test_render_sin_margenes_no_pone_la_seccion():
    """Un brief viejo, sin la clave, se sigue renderizando."""
    md = render.render_markdown(_brief_ejemplo(), hoy=date(2026, 12, 7))
    assert "Margen por formato" not in md
