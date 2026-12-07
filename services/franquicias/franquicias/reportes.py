"""
Reportes de ventas por período: cálculo (``resumen``) y exportación a PDF (``pdf_resumen``).

Todo se calcula solo con órdenes NO anuladas; las anuladas se informan aparte para que
el dueño vea cuánto se anuló y por qué, sin que ensucien las cifras de ventas.
"""
import io
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.db.models.functions import ExtractHour

from .models import Cobro, DetalleVenta, Franquicia, MovimientoInventario, Pago, Venta

METODO = {
    "EFECTIVO": "Efectivo",
    "TRANSFERENCIA": "Transferencia",
    "DEUNA": "De una (QR)",
    "TARJETA": "Tarjeta",
}
ENTREGA = {"MESA": "En mesa", "LLEVAR": "Para llevar", "DOMICILIO": "Domicilio"}
SIN_VENDEDOR = "Sin registrar"


def _m(valor):
    """Dinero como número con 2 decimales (JSON friendly)."""
    return float(Decimal(valor or 0).quantize(Decimal("0.01")))


def _zona():
    return ZoneInfo(settings.PRINT_TIMEZONE)


def resumen(franquicia_id, desde, hasta):
    """Resumen completo de ``desde`` a ``hasta`` (inclusive, por fecha de venta)."""
    todas = Venta.objects.filter(fecha_venta__range=(desde, hasta))
    if franquicia_id:
        todas = todas.filter(franquicia_id=franquicia_id)
    # Solo cuentan las órdenes ya pagadas por completo; las cuentas abiertas se informan aparte.
    activas = todas.filter(anulada=False, estado="PAGADA")
    abiertas = todas.filter(anulada=False, estado="ABIERTA")
    anuladas = todas.filter(anulada=True)

    tot = activas.aggregate(cantidad=Count("id"), monto=Sum("monto_total"), envases=Sum("costo_envase"))
    cantidad = tot["cantidad"] or 0
    monto = Decimal(tot["monto"] or 0)

    # Por método: según los pagos de cada cobro vigente; las ventas anteriores a los cobros
    # (sin pagos registrados) se cuentan por su método único.
    acum = {}
    con_pagos = Pago.objects.filter(venta__in=activas).filter(
        Q(cobro__isnull=True) | Q(cobro__anulado=False)
    )
    for r in con_pagos.values("metodo").annotate(cantidad=Count("id"), monto=Sum("monto")):
        acum[r["metodo"]] = [r["cantidad"], Decimal(r["monto"] or 0)]
    for r in activas.filter(pagos__isnull=True).exclude(metodo_pago__in=["MIXTO", "PENDIENTE"]).values(
        "metodo_pago"
    ).annotate(cantidad=Count("id"), monto=Sum("monto_total")):
        a = acum.setdefault(r["metodo_pago"], [0, Decimal("0")])
        a[0] += r["cantidad"]; a[1] += Decimal(r["monto"] or 0)
    por_metodo = sorted(
        [{"clave": k, "nombre": METODO.get(k, k), "cantidad": c, "monto": _m(m)}
         for k, (c, m) in acum.items()],
        key=lambda x: -x["monto"],
    )
    pagos_divididos = activas.filter(metodo_pago="MIXTO").count()
    ab = abiertas.aggregate(cantidad=Count("id"), monto=Sum("monto_total"))
    cobrado_abiertas = Cobro.objects.filter(venta__in=abiertas, anulado=False).aggregate(t=Sum("total"))["t"] or 0
    por_cobrar = {
        "cantidad": ab["cantidad"] or 0,
        "monto": _m(Decimal(ab["monto"] or 0) - Decimal(cobrado_abiertas)),
    }
    por_entrega = [
        {"clave": r["tipo_entrega"], "nombre": ENTREGA.get(r["tipo_entrega"], r["tipo_entrega"]),
         "cantidad": r["cantidad"], "monto": _m(r["monto"])}
        for r in activas.values("tipo_entrega").annotate(cantidad=Count("id"), monto=Sum("monto_total"))
        .order_by("-monto")
    ]
    por_dia = [
        {"fecha": r["fecha_venta"].isoformat(), "cantidad": r["cantidad"], "monto": _m(r["monto"])}
        for r in activas.values("fecha_venta").annotate(cantidad=Count("id"), monto=Sum("monto_total"))
        .order_by("fecha_venta")
    ]
    por_hora = [
        {"hora": r["hora"], "cantidad": r["cantidad"], "monto": _m(r["monto"])}
        for r in activas.annotate(hora=ExtractHour("creado_en", tzinfo=_zona()))
        .values("hora").annotate(cantidad=Count("id"), monto=Sum("monto_total")).order_by("hora")
    ]

    productos_vendidos = (
        DetalleVenta.objects.filter(venta__in=activas).aggregate(n=Sum("cantidad"))["n"] or 0
    )
    mas_vendidos = [
        {"item_id": r["item_id"], "nombre": r["item__nombre"],
         "cantidad": r["cantidad"], "monto": _m(r["monto"])}
        for r in DetalleVenta.objects.filter(venta__in=activas)
        .values("item_id", "item__nombre")
        .annotate(cantidad=Sum("cantidad"), monto=Sum("subtotal"))
        .order_by("-cantidad", "-monto")[:25]
    ]

    por_vendedor = []
    for r in (activas.values("vendedor_nombre")
              .annotate(cantidad=Count("id"), monto=Sum("monto_total")).order_by("-monto")):
        n = r["cantidad"] or 0
        por_vendedor.append({
            "nombre": r["vendedor_nombre"] or SIN_VENDEDOR,
            "cantidad": n, "monto": _m(r["monto"]),
            "ticket_promedio": _m(Decimal(r["monto"] or 0) / n) if n else 0,
        })

    z = _zona()
    lista_anuladas = [
        {"numero_orden": v.numero_orden or v.id, "monto": _m(v.monto_total),
         "motivo": v.motivo_anulacion, "por": v.anulada_por_nombre or "—",
         "en": v.anulada_en.astimezone(z).strftime("%d/%m/%Y %H:%M") if v.anulada_en else ""}
        for v in anuladas.order_by("-anulada_en")[:50]
    ]
    anul = anuladas.aggregate(cantidad=Count("id"), monto=Sum("monto_total"))

    consumo = [
        {"nombre": r["materia_prima__nombre"], "unidad": (r["materia_prima__unidad"] or "").lower(),
         "cantidad": float(r["total"] or 0)}
        for r in MovimientoInventario.objects.filter(
            tipo=MovimientoInventario.Tipo.SALIDA, venta__in=todas.filter(anulada=False))
        .values("materia_prima__nombre", "materia_prima__unidad")
        .annotate(total=Sum("cantidad")).order_by("-total")[:40]
    ]

    return {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "totales": {
            "ordenes": cantidad,
            "ingresos": _m(monto),
            "ticket_promedio": _m(monto / cantidad) if cantidad else 0,
            "envases": _m(tot["envases"]),
            "productos_vendidos": productos_vendidos,
        },
        "por_metodo_pago": por_metodo,
        "cuentas_divididas": pagos_divididos,
        "por_cobrar": por_cobrar,
        "por_tipo_entrega": por_entrega,
        "por_dia": por_dia,
        "por_hora": por_hora,
        "mas_vendidos": mas_vendidos,
        "por_vendedor": por_vendedor,
        "anuladas": {"cantidad": anul["cantidad"] or 0, "monto": _m(anul["monto"]),
                     "detalle": lista_anuladas},
        "consumo": consumo,
    }


# ----------------------------------------------------------------------
#  PDF
# ----------------------------------------------------------------------
def _fecha(iso):
    return datetime.fromisoformat(iso).strftime("%d/%m/%Y")


def _dinero(v):
    return f"${v:,.2f}"


def pdf_resumen(datos, franquicia_nombre, generado_por=""):
    """Devuelve los bytes de un PDF A4 con el resumen ya calculado por ``resumen``."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    marca = colors.HexColor("#f26a1b")
    gris = colors.HexColor("#6b6b6b")
    base = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=base["Title"], fontSize=18, textColor=colors.HexColor("#1f1f1f"),
                        alignment=0, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=base["Normal"], fontSize=10, textColor=gris, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontSize=12, textColor=marca,
                        spaceBefore=14, spaceAfter=6)
    nota = ParagraphStyle("nota", parent=base["Normal"], fontSize=8, textColor=gris)

    def tabla(cabecera, filas, anchos, derecha=()):
        data = [cabecera] + (filas or [["Sin datos en este período"] + [""] * (len(cabecera) - 1)])
        t = Table(data, colWidths=anchos, repeatRows=1)
        estilo = [
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
            ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4efe9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1f1f1f")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fbf9f6")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#e4ddd3")),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        for c in derecha:
            estilo.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
        t.setStyle(TableStyle(estilo))
        return t

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.6 * cm,
                            title=f"Reporte de ventas {franquicia_nombre}", author="FRANQOR")
    ancho = A4[0] - 3.6 * cm
    el = []
    periodo = (_fecha(datos["desde"]) if datos["desde"] == datos["hasta"]
               else f"{_fecha(datos['desde'])} al {_fecha(datos['hasta'])}")
    el += [Paragraph("Reporte de ventas", h1),
           Paragraph(f"<b>{franquicia_nombre}</b> · Período: {periodo}", sub)]

    t = datos["totales"]
    kpi = Table(
        [[_dinero(t["ingresos"]), str(t["ordenes"]), _dinero(t["ticket_promedio"]), str(t["productos_vendidos"])],
         ["Ingresos", "Órdenes", "Ticket promedio", "Productos vendidos"]],
        colWidths=[ancho / 4] * 4)
    kpi.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 15), ("TEXTCOLOR", (0, 0), (-1, 0), marca),
        ("FONT", (0, 1), (-1, 1), "Helvetica", 8), ("TEXTCOLOR", (0, 1), (-1, 1), gris),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e4ddd3")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#efe9df")),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    el.append(kpi)
    if t["envases"]:
        el.append(Spacer(1, 4))
        el.append(Paragraph(f"Incluye {_dinero(t['envases'])} cobrados por envases.", nota))

    el.append(Paragraph("Ventas por método de pago", h2))
    el.append(tabla(["Método", "Órdenes", "Monto"],
                    [[r["nombre"], r["cantidad"], _dinero(r["monto"])] for r in datos["por_metodo_pago"]],
                    [ancho * .55, ancho * .2, ancho * .25], derecha=(1, 2)))

    el.append(Paragraph("Ventas por tipo de entrega", h2))
    el.append(tabla(["Tipo", "Órdenes", "Monto"],
                    [[r["nombre"], r["cantidad"], _dinero(r["monto"])] for r in datos["por_tipo_entrega"]],
                    [ancho * .55, ancho * .2, ancho * .25], derecha=(1, 2)))

    if len(datos["por_dia"]) > 1:
        el.append(Paragraph("Ventas por día", h2))
        el.append(tabla(["Fecha", "Órdenes", "Monto"],
                        [[_fecha(r["fecha"]), r["cantidad"], _dinero(r["monto"])] for r in datos["por_dia"]],
                        [ancho * .55, ancho * .2, ancho * .25], derecha=(1, 2)))

    el.append(Paragraph("Productos más vendidos", h2))
    el.append(tabla(["#", "Producto", "Cantidad", "Monto"],
                    [[i + 1, r["nombre"], r["cantidad"], _dinero(r["monto"])]
                     for i, r in enumerate(datos["mas_vendidos"])],
                    [ancho * .08, ancho * .52, ancho * .15, ancho * .25], derecha=(2, 3)))

    el.append(Paragraph("Ventas por vendedor", h2))
    el.append(tabla(["Vendedor", "Órdenes", "Monto", "Ticket promedio"],
                    [[r["nombre"], r["cantidad"], _dinero(r["monto"]), _dinero(r["ticket_promedio"])]
                     for r in datos["por_vendedor"]],
                    [ancho * .4, ancho * .15, ancho * .22, ancho * .23], derecha=(1, 2, 3)))

    if datos["por_hora"]:
        el.append(Paragraph("Ventas por hora", h2))
        el.append(tabla(["Hora", "Órdenes", "Monto"],
                        [[f"{r['hora']:02d}:00", r["cantidad"], _dinero(r["monto"])] for r in datos["por_hora"]],
                        [ancho * .55, ancho * .2, ancho * .25], derecha=(1, 2)))

    if datos["consumo"]:
        el.append(Paragraph("Consumo de insumos", h2))
        el.append(tabla(["Insumo", "Cantidad"],
                        [[r["nombre"], f"{r['cantidad']:g} {r['unidad']}"] for r in datos["consumo"]],
                        [ancho * .65, ancho * .35], derecha=(1,)))

    an = datos["anuladas"]
    el.append(Paragraph("Órdenes anuladas", h2))
    el.append(Paragraph(f"{an['cantidad']} orden(es) anulada(s) por {_dinero(an['monto'])} "
                        f"(no se cuentan en las ventas de arriba).", nota))
    el.append(Spacer(1, 4))
    el.append(tabla(["Orden", "Monto", "Anulada por", "Fecha", "Motivo"],
                    [[f"#{r['numero_orden']}", _dinero(r["monto"]), r["por"], r["en"], r["motivo"]]
                     for r in an["detalle"]],
                    [ancho * .1, ancho * .14, ancho * .18, ancho * .2, ancho * .38], derecha=(1,)))

    ahora = datetime.now(_zona()).strftime("%d/%m/%Y %H:%M")
    el.append(Spacer(1, 14))
    el.append(Paragraph(f"Generado el {ahora}" + (f" por {generado_por}" if generado_por else ""), nota))

    def pie(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(gris)
        canvas.drawString(1.8 * cm, 1 * cm, "FRANQOR · Reporte de ventas")
        canvas.drawRightString(A4[0] - 1.8 * cm, 1 * cm, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    def es_titulo(f):
        return isinstance(f, Paragraph) and f.style.name == "h2"

    # Cada título viaja con su tabla (sin títulos huérfanos al final de una página).
    agrupado, i = [], 0
    while i < len(el):
        if es_titulo(el[i]):
            grupo = [el[i]]
            i += 1
            while i < len(el) and not es_titulo(el[i]):
                grupo.append(el[i])
                i += 1
            agrupado.append(KeepTogether(grupo))
        else:
            agrupado.append(el[i])
            i += 1

    doc.build(agrupado, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()


def nombre_franquicia(franquicia_id):
    f = Franquicia.objects.filter(pk=franquicia_id).first() if franquicia_id else None
    return f.nombre if f else "Todas las franquicias"
