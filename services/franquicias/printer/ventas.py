"""
Impresión automática al registrar una venta.

``imprimir_venta`` se llama justo DESPUÉS de guardar la venta y deja en cola, en la
impresora de ESA franquicia, la comanda de cocina y el ticket de venta (con apertura
de caja). El agente del local los recoge y los imprime.

Regla de oro: la impresión NUNCA puede tumbar ni deshacer una venta. Si no hay
impresora o algo falla, la venta queda guardada igual y se devuelve el motivo para
que el POS lo muestre (el cajero puede reimprimir después).
"""
import logging

from django.db import transaction
from django.utils import timezone

from .models import Printer, PrintJob
from .views import (
    _generate_kitchen_ticket,
    _generate_pos_ticket,
    _get_franquicia,
    _json_safe,
)

logger = logging.getLogger(__name__)

ENCOLADA = "encolada"
SIN_IMPRESORA = "sin_impresora"
ERROR = "error"

_ETIQUETA_PAGO = {
    "EFECTIVO": "Efectivo",
    "TRANSFERENCIA": "Transferencia",
    "DEUNA": "De una (QR)",
    "TARJETA": "Tarjeta",
}


def _datos_de_impresion(venta, cobro=None, lineas=None):
    """
    Arma el mismo formato que usan los endpoints manuales de impresión.
    ``cobro``: ticket de UN cobro (solo sus productos y sus pagos). ``lineas``: lista de
    ``(detalle, cantidad)`` para una comanda parcial (productos recién agregados).
    """
    if lineas is not None:
        filas = [(d.item.nombre, c, d.precio_unitario, d.item_id) for d, c in lineas]
    elif cobro is not None:
        filas = [(ci.item.nombre, ci.cantidad, ci.precio_unitario, ci.item_id)
                 for ci in cobro.items.select_related("item")]
    else:
        filas = [(d.item.nombre, d.cantidad, d.precio_unitario, d.item_id)
                 for d in venta.detalles.select_related("item").all()]
    items = [
        {
            "name": nombre,
            "quantity": int(cant),
            "price": float(precio),
            "total": float(precio * cant),
            "note": "",
            "product_id": str(item_id),
        }
        for nombre, cant, precio, item_id in filas
    ]
    if cobro is not None:
        total = float(cobro.total)
        envase = float(cobro.envase or 0)
    else:
        total = float(venta.monto_total)
        envase = float(venta.costo_envase or 0)

    if venta.tipo_entrega == "LLEVAR":
        mesa = "PARA LLEVAR"
    elif venta.tipo_entrega == "DOMICILIO":
        mesa = "DOMICILIO"
    else:
        mesa = str(venta.mesa) if venta.mesa else "N/A"

    cliente = venta.cliente.nombre if venta.cliente_id and venta.cliente else "CONSUMIDOR FINAL"

    numero = str(venta.numero_orden or venta.id)
    # Cuenta dividida: el ticket dice a qué pago de la orden corresponde.
    if cobro is not None and not (cobro.numero == 1 and venta.estado == "PAGADA"):
        numero = f"{numero} (pago {cobro.numero})"

    # Pagos: uno por cada parte del cobro. En efectivo se muestra lo recibido y el cambio.
    pagos = []
    origen = cobro.pagos.all() if cobro is not None else venta.pagos.all()
    for p in origen:
        if p.metodo == "EFECTIVO" and p.recibido is not None:
            aplicado, cambio = float(p.recibido), max(float(p.recibido - p.monto), 0.0)
        else:
            aplicado, cambio = float(p.monto), 0.0
        pagos.append({
            "method_name": _ETIQUETA_PAGO.get(p.metodo, p.metodo),
            "currency_code": "USD",
            "amount_applied": aplicado,
            "change_amount": cambio,
        })
    if not pagos and cobro is None and venta.estado == "PAGADA":  # ventas antiguas
        recibido = float(venta.monto_recibido) if venta.monto_recibido is not None else None
        if venta.metodo_pago == "EFECTIVO" and recibido is not None:
            aplicado, cambio = recibido, max(recibido - total, 0.0)
        else:
            aplicado, cambio = total, 0.0
        pagos = [{
            "method_name": _ETIQUETA_PAGO.get(venta.metodo_pago, venta.metodo_pago),
            "currency_code": "USD",
            "amount_applied": aplicado,
            "change_amount": cambio,
        }]

    return {
        "order_number": numero,
        "customer_name": cliente,
        "table_number": mesa,
        "items": items,
        "subtotal": round(total - envase, 2),   # solo productos
        "envase": envase,
        "discount": 0,
        "total": total,
        "notes": "",
        "printed_at": timezone.now().isoformat(),
        "payments_list": pagos,
    }


def imprimir_venta(venta, cobro=None, con_comanda=True, con_ticket=True, lineas_comanda=None):
    """
    Encola comanda + ticket de la venta. Devuelve un dict para el POS:
    ``{"estado": "encolada" | "sin_impresora" | "error", "detalle": str}``.
    No lanza excepciones.
    """
    try:
        printer = Printer.get_for_franquicia(venta.franquicia_id)
        if not printer:
            logger.info("Venta %s (F%s): sin impresora activa, no se imprime",
                        venta.id, venta.franquicia_id)
            return {"estado": SIN_IMPRESORA,
                    "detalle": "Esta franquicia no tiene una impresora activa configurada."}

        franquicia = _get_franquicia(venta.franquicia_id)

        with transaction.atomic():  # comanda y ticket salen juntos o no salen
            if con_comanda:
                # La cocina recibe lo pedido (toda la orden, o solo lo recién agregado).
                data_c = _datos_de_impresion(venta, lineas=lineas_comanda)
                PrintJob.objects.create(
                    franquicia_id=venta.franquicia_id, printer=printer,
                    document_type="kitchen_order",
                    content=_generate_kitchen_ticket(printer, data_c, data_c["items"]),
                    data=_json_safe(data_c), open_cash_drawer=False, status="pending")
            if con_ticket:
                data = _datos_de_impresion(venta, cobro=cobro)
                PrintJob.objects.create(
                    franquicia_id=venta.franquicia_id, printer=printer,
                    document_type="receipt",
                    content=_generate_pos_ticket(printer, data, franquicia),
                    data=_json_safe(data), open_cash_drawer=True, status="pending")

        return {"estado": ENCOLADA, "detalle": f"Enviado a «{printer.name}»."}
    except Exception:  # la venta ya está guardada: jamás propagar
        logger.exception("Venta %s (F%s): falló al encolar la impresión",
                         getattr(venta, "id", "?"), getattr(venta, "franquicia_id", "?"))
        return {"estado": ERROR, "detalle": "No se pudo enviar a imprimir."}
