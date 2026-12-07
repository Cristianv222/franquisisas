"""Lógica de negocio: venta con descuento de inventario (y bloqueo por stock)."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from core.email import enviar_alerta_stock

from .models import (
    Cliente,
    Cobro,
    CobroItem,
    DetalleVenta,
    Franquicia,
    FranquiciaMenu,
    Inventario,
    Item,
    MateriaPrima,
    MovimientoInventario,
    Pago,
    RegistroAuditoria,
    Sucursal,
    Venta,
)


def menus_asignados(franquicia_id):
    return set(
        FranquiciaMenu.objects.filter(franquicia_id=franquicia_id).values_list(
            "menu_id", flat=True
        )
    )


def item_visible(item, franquicia_id, menus=None):
    """Un item es visible si es exclusivo de la franquicia o pertenece a un menú asignado."""
    if item.franquicia_id == franquicia_id:
        return True
    if menus is None:
        menus = menus_asignados(franquicia_id)
    return item.menu_id in menus


@transaction.atomic
def registrar_compra(*, materia_prima_id, cantidad, precio=None, motivo="Compra a bodega general"):
    """Entrada de stock a la BODEGA GENERAL (compra a proveedor). Opcionalmente
    actualiza el costo unitario del insumo."""
    cantidad = Decimal(str(cantidad))
    if cantidad <= 0:
        raise ValidationError({"cantidad": "La cantidad debe ser mayor a cero."})
    mp = MateriaPrima.objects.select_for_update().get(pk=materia_prima_id)
    mp.stock_central = mp.stock_central + cantidad
    campos = ["stock_central", "actualizado_en"]
    if precio not in (None, ""):
        mp.precio = Decimal(str(precio))
        campos.append("precio")
    mp.save(update_fields=campos)
    MovimientoInventario.objects.create(
        franquicia_id=None,
        materia_prima_id=materia_prima_id,
        tipo=MovimientoInventario.Tipo.COMPRA,
        cantidad=cantidad,
        motivo=motivo,
    )
    return mp


@transaction.atomic
def transferir_a_franquicia(*, franquicia_id, materia_prima_id, cantidad, umbral=None,
                            motivo="Transferencia desde bodega general"):
    """Mueve stock de la BODEGA GENERAL a UNA franquicia. Descuenta del general
    y se BLOQUEA si el general no alcanza."""
    cantidad = Decimal(str(cantidad))
    if cantidad <= 0:
        raise ValidationError({"cantidad": "La cantidad debe ser mayor a cero."})

    mp = MateriaPrima.objects.select_for_update().get(pk=materia_prima_id)
    if mp.stock_central < cantidad:
        raise ValidationError(
            {
                "detail": (
                    f"La bodega general no tiene stock suficiente de {mp.nombre}. "
                    f"Disponible: {mp.stock_central} {mp.unidad.lower()}."
                ),
                "disponible": str(mp.stock_central),
            }
        )

    # Descuenta del general.
    mp.stock_central = mp.stock_central - cantidad
    mp.save(update_fields=["stock_central", "actualizado_en"])

    # Suma al inventario de la franquicia.
    inv, _ = Inventario.objects.select_for_update().get_or_create(
        franquicia_id=franquicia_id,
        materia_prima_id=materia_prima_id,
        defaults={"cantidad_actual": 0},
    )
    inv.cantidad_actual = inv.cantidad_actual + cantidad
    campos = ["cantidad_actual", "actualizado_en"]
    if umbral not in (None, ""):
        inv.umbral_minimo = Decimal(str(umbral))
        campos.append("umbral_minimo")
    inv.save(update_fields=campos)

    MovimientoInventario.objects.create(
        franquicia_id=franquicia_id,
        materia_prima_id=materia_prima_id,
        tipo=MovimientoInventario.Tipo.TRANSFERENCIA,
        cantidad=cantidad,
        motivo=motivo,
    )
    return inv


def _validar_lineas(lineas, franquicia_id):
    """Valida los productos pedidos. -> (total, [(item, cantidad, subtotal)], consumo)."""
    if not lineas:
        raise ValidationError({"detalles": "Debe incluir al menos una línea."})
    menus = menus_asignados(franquicia_id)
    total = Decimal("0")
    detalles = []
    consumo = {}  # materia_prima_id -> cantidad requerida total
    for linea in lineas:
        try:
            item = Item.objects.prefetch_related("receta").get(pk=linea["item"])
        except Item.DoesNotExist:
            raise ValidationError({"detalles": f"El item {linea['item']} no existe."})
        if item.estado != Item.Estado.ACTIVO or not item_visible(item, franquicia_id, menus):
            raise ValidationError(
                {"detalles": f"El item {item.id} no está disponible para esta franquicia."}
            )
        cantidad = linea["cantidad"]
        subtotal = item.precio * cantidad
        total += subtotal
        detalles.append((item, cantidad, subtotal))
        for receta in item.receta.all():
            consumo[receta.materia_prima_id] = consumo.get(
                receta.materia_prima_id, Decimal("0")
            ) + receta.cantidad * cantidad
    return total, detalles, consumo


def _bloquear_stock(franquicia_id, consumo):
    """Bloqueo por stock: valida contra el inventario (con lock de filas)."""
    inventarios = {
        inv.materia_prima_id: inv
        for inv in Inventario.objects.select_for_update().filter(
            franquicia_id=franquicia_id, materia_prima_id__in=list(consumo.keys())
        )
    }
    faltantes = [
        mp_id
        for mp_id, requerido in consumo.items()
        if (inventarios.get(mp_id) is None or inventarios[mp_id].cantidad_actual < requerido)
    ]
    if faltantes:
        raise ValidationError(
            {
                "detail": "Stock insuficiente de materia prima; el item queda bloqueado hasta reponer.",
                "materia_prima_ids": faltantes,
            }
        )
    return inventarios


def _descontar_stock(franquicia_id, inventarios, consumo, venta):
    bajos = []
    for mp_id, requerido in consumo.items():
        inv = inventarios[mp_id]
        antes = inv.cantidad_actual
        inv.cantidad_actual = antes - requerido
        inv.save(update_fields=["cantidad_actual", "actualizado_en"])
        MovimientoInventario.objects.create(
            franquicia_id=franquicia_id,
            materia_prima_id=mp_id,
            tipo=MovimientoInventario.Tipo.SALIDA,
            cantidad=requerido,
            venta=venta,
            motivo="Venta",
        )
        if antes > inv.umbral_minimo and inv.cantidad_actual <= inv.umbral_minimo:
            bajos.append(inv)
    if bajos:
        _alertar_stock_bajo(franquicia_id, bajos)


def _reponer_stock(venta, consumo, motivo):
    for mp_id, cantidad in consumo.items():
        inv = (
            Inventario.objects.select_for_update()
            .filter(franquicia_id=venta.franquicia_id, materia_prima_id=mp_id)
            .first()
        )
        if inv is None or cantidad <= 0:
            continue
        inv.cantidad_actual = inv.cantidad_actual + cantidad
        inv.save(update_fields=["cantidad_actual", "actualizado_en"])
        MovimientoInventario.objects.create(
            franquicia_id=venta.franquicia_id,
            materia_prima_id=mp_id,
            tipo=MovimientoInventario.Tipo.ENTRADA,
            cantidad=cantidad,
            venta=venta,
            motivo=motivo,
        )


def _normalizar_pagos(pagos, metodo_pago, monto_recibido, total):
    """
    Pagos de UN cobro. Con lista de pagos (pago mixto) deben sumar EXACTAMENTE ``total``.
    Sin lista: un único pago por el total. -> (filas, resumen_metodo)
    filas = [(metodo, monto, recibido, referencia)]
    """
    validos = {c[0] for c in Venta.MetodoPago.choices if c[0] not in ("MIXTO", "PENDIENTE")}
    if pagos:
        filas = []
        for p in pagos:
            metodo = p.get("metodo")
            if metodo not in validos:
                raise ValidationError({"pagos": f"Método de pago inválido: {metodo}."})
            monto = Decimal(str(p.get("monto")))
            if monto <= 0:
                raise ValidationError({"pagos": "Cada pago debe ser mayor a 0."})
            rec = p.get("recibido")
            rec = Decimal(str(rec)) if rec not in (None, "") else None
            if metodo == Venta.MetodoPago.EFECTIVO:
                if rec is not None and rec < monto:
                    raise ValidationError({"pagos": "El efectivo recibido no cubre su parte."})
            else:
                rec = None
            filas.append((metodo, monto, rec, (p.get("referencia") or "")[:100]))
        suma = sum((f[1] for f in filas), Decimal("0"))
        if suma != total:
            raise ValidationError(
                {"pagos": f"Los pagos suman ${suma} y el total es ${total}. Deben coincidir."}
            )
        return filas
    if metodo_pago not in validos:
        raise ValidationError({"metodo_pago": "Indica el método de pago."})
    recibido = None
    if monto_recibido not in (None, ""):
        recibido = Decimal(str(monto_recibido))
        if metodo_pago == Venta.MetodoPago.EFECTIVO and recibido < total:
            raise ValidationError(
                {"monto_recibido": "El monto recibido no cubre el total de la venta."}
            )
    return [(metodo_pago, total, recibido if metodo_pago == Venta.MetodoPago.EFECTIVO else None, "")]


def pendientes(venta):
    """-> ({detalle_id: cantidad_pendiente}, envase_pendiente)."""
    pagado = {}
    for ci in CobroItem.objects.filter(cobro__venta=venta, cobro__anulado=False):
        pagado[ci.detalle_id] = pagado.get(ci.detalle_id, 0) + ci.cantidad
    pend = {d.id: d.cantidad - pagado.get(d.id, 0) for d in venta.detalles.all()}
    envase_pagado = sum(
        (c.envase for c in venta.cobros.filter(anulado=False)), Decimal("0")
    )
    return pend, (venta.costo_envase or Decimal("0")) - envase_pagado


def _recalcular(venta):
    """Estado de la orden (abierta/pagada) y resumen del método según sus cobros vigentes."""
    pend, envase_pend = pendientes(venta)
    quedan = any(c > 0 for c in pend.values()) or envase_pend > 0
    pagos = list(Pago.objects.filter(cobro__venta=venta, cobro__anulado=False))
    venta.estado = Venta.Estado.ABIERTA if quedan else Venta.Estado.PAGADA
    if not pagos:
        venta.metodo_pago = Venta.MetodoPago.PENDIENTE
        venta.monto_recibido = None
    elif len(pagos) == 1:
        venta.metodo_pago = pagos[0].metodo
        venta.monto_recibido = pagos[0].recibido
    else:
        venta.metodo_pago = Venta.MetodoPago.MIXTO
        venta.monto_recibido = None
    venta.save(update_fields=["estado", "metodo_pago", "monto_recibido", "monto_total", "actualizado_en"])


def _crear_cobro(venta, fecha, partes, envase, filas, usuario_id="", usuario_nombre=""):
    """partes = [(detalle, cantidad)]. Crea el cobro, sus productos y sus pagos."""
    numero = (venta.cobros.aggregate(m=Max("numero"))["m"] or 0) + 1
    subtotal = sum((d.precio_unitario * c for d, c in partes), Decimal("0"))
    cobro = Cobro.objects.create(
        venta=venta, numero=numero, fecha=fecha, subtotal=subtotal, envase=envase,
        total=subtotal + envase, cobrado_por_id=str(usuario_id or ""),
        cobrado_por_nombre=usuario_nombre or "",
    )
    CobroItem.objects.bulk_create(
        [CobroItem(cobro=cobro, detalle=d, item_id=d.item_id, cantidad=c,
                   precio_unitario=d.precio_unitario) for d, c in partes]
    )
    Pago.objects.bulk_create(
        [Pago(venta=venta, cobro=cobro, metodo=m, monto=mo, recibido=r, referencia=ref)
         for m, mo, r, ref in filas]
    )
    return cobro


@transaction.atomic
def registrar_venta(*, franquicia_id, sucursal_id, fecha_venta, metodo_pago, lineas,
                    cliente_id=None, mesa=None, tipo_entrega=Venta.TipoEntrega.MESA,
                    monto_recibido=None, vendedor_id="", vendedor_nombre="", pagos=None,
                    abierta=False):
    """
    Registra una orden. Normal: queda pagada con un cobro. ``abierta=True``: la orden se
    guarda sin cobrar (cuenta de una mesa) y se cobra después, por partes si hace falta.
    """
    if not lineas:
        raise ValidationError({"detalles": "Debe incluir al menos una línea."})

    if sucursal_id and not Sucursal.objects.filter(
        id=sucursal_id, franquicia_id=franquicia_id
    ).exists():
        raise ValidationError({"sucursal": "La sucursal no pertenece a esta franquicia."})

    if cliente_id and not Cliente.objects.filter(
        id=cliente_id, franquicia_id=franquicia_id
    ).exists():
        raise ValidationError({"cliente": "El cliente no pertenece a esta franquicia."})

    total, detalles, consumo = _validar_lineas(lineas, franquicia_id)

    # Envases: las órdenes para llevar / domicilio llevan un cargo fijo configurado por la
    # franquicia. Si aún no lo configuró (NULL), no se puede vender de esta forma.
    costo_envase = Decimal("0")
    if tipo_entrega in (Venta.TipoEntrega.LLEVAR, Venta.TipoEntrega.DOMICILIO):
        franquicia = Franquicia.objects.filter(pk=franquicia_id).first()
        tarifa = franquicia.tarifa_envase if franquicia else None
        if tarifa is None:
            raise ValidationError(
                {
                    "detail": "Configura la tarifa de envases antes de vender para llevar o a domicilio.",
                    "codigo": "tarifa_envase_no_configurada",
                }
            )
        costo_envase = tarifa
        total += costo_envase

    inventarios = _bloquear_stock(franquicia_id, consumo)

    # Nº de orden continuo por franquicia.
    ultimo = (
        Venta.objects.filter(franquicia_id=franquicia_id).aggregate(
            m=Max("numero_orden")
        )["m"]
        or 0
    )

    filas = None
    if not abierta:
        filas = _normalizar_pagos(pagos, metodo_pago, monto_recibido, total)

    venta = Venta.objects.create(
        franquicia_id=franquicia_id,
        numero_orden=ultimo + 1,
        sucursal_id=sucursal_id,
        cliente_id=cliente_id,
        tipo_entrega=tipo_entrega or Venta.TipoEntrega.MESA,
        mesa=mesa if tipo_entrega == Venta.TipoEntrega.MESA else None,
        fecha_venta=fecha_venta,
        estado=Venta.Estado.ABIERTA if abierta else Venta.Estado.PAGADA,
        metodo_pago=Venta.MetodoPago.PENDIENTE if abierta else metodo_pago or "",
        monto_total=total,
        costo_envase=costo_envase,
        vendedor_id=str(vendedor_id or ""),
        vendedor_nombre=vendedor_nombre or "",
    )
    creados = DetalleVenta.objects.bulk_create(
        [
            DetalleVenta(
                venta=venta,
                item=item,
                cantidad=cantidad,
                precio_unitario=item.precio,
                subtotal=subtotal,
            )
            for item, cantidad, subtotal in detalles
        ]
    )
    _descontar_stock(franquicia_id, inventarios, consumo, venta)

    if not abierta:
        _crear_cobro(
            venta, fecha_venta, [(d, d.cantidad) for d in creados], costo_envase, filas,
            usuario_id=vendedor_id, usuario_nombre=vendedor_nombre,
        )
        _recalcular(venta)
    return venta


@transaction.atomic
def agregar_items(*, venta_id, lineas, franquicia_id=None):
    """Agrega productos a una cuenta abierta (descuenta stock). -> (venta, [detalles nuevos])."""
    qs = Venta.objects.select_for_update().filter(pk=venta_id)
    if franquicia_id is not None:
        qs = qs.filter(franquicia_id=franquicia_id)
    venta = qs.first()
    if venta is None:
        raise NotFound("Orden no encontrada.")
    if venta.anulada or venta.estado != Venta.Estado.ABIERTA:
        raise ValidationError({"detail": "Solo se pueden agregar productos a una cuenta abierta."})

    total, detalles, consumo = _validar_lineas(lineas, venta.franquicia_id)
    inventarios = _bloquear_stock(venta.franquicia_id, consumo)
    nuevos = []
    for item, cantidad, subtotal in detalles:
        existente = venta.detalles.filter(item=item, precio_unitario=item.precio).first()
        if existente:  # mismo producto y precio: se suma a la línea existente
            existente.cantidad += cantidad
            existente.subtotal += subtotal
            existente.save(update_fields=["cantidad", "subtotal", "actualizado_en"])
            nuevos.append((existente, cantidad))
        else:
            d = DetalleVenta.objects.create(
                venta=venta, item=item, cantidad=cantidad,
                precio_unitario=item.precio, subtotal=subtotal,
            )
            nuevos.append((d, cantidad))
    _descontar_stock(venta.franquicia_id, inventarios, consumo, venta)
    venta.monto_total += total
    venta.save(update_fields=["monto_total", "actualizado_en"])
    return venta, nuevos


@transaction.atomic
def cobrar_venta(*, venta_id, fecha, items=None, metodo_pago=None, monto_recibido=None,
                 pagos=None, usuario_id="", usuario_nombre="", franquicia_id=None):
    """
    Cobra una parte (o todo lo que falta) de una cuenta abierta. ``items`` = lista de
    ``{"detalle": id, "cantidad": n}``; sin ella se cobra todo lo pendiente. El envase se
    cobra junto con el primer cobro. -> (venta, cobro)
    """
    qs = Venta.objects.select_for_update().filter(pk=venta_id)
    if franquicia_id is not None:
        qs = qs.filter(franquicia_id=franquicia_id)
    venta = qs.first()
    if venta is None:
        raise NotFound("Orden no encontrada.")
    if venta.anulada:
        raise ValidationError({"detail": "Esta orden está anulada."})
    if venta.estado != Venta.Estado.ABIERTA:
        raise ValidationError({"detail": "Esta orden ya está pagada por completo."})

    pend, envase_pend = pendientes(venta)
    detalles = {d.id: d for d in venta.detalles.all()}
    if items:
        pedido = {}
        for it in items:
            did, cant = int(it["detalle"]), int(it["cantidad"])
            if did not in detalles:
                raise ValidationError({"items": "Un producto no pertenece a esta orden."})
            if cant <= 0:
                continue
            pedido[did] = pedido.get(did, 0) + cant
    else:
        pedido = {did: c for did, c in pend.items() if c > 0}
    if not pedido:
        raise ValidationError({"items": "Elige al menos un producto para cobrar."})
    for did, cant in pedido.items():
        if cant > pend.get(did, 0):
            raise ValidationError(
                {"items": f"De «{detalles[did].item.nombre}» solo quedan {pend.get(did, 0)} por cobrar."}
            )

    partes = [(detalles[did], cant) for did, cant in pedido.items()]
    envase = envase_pend if envase_pend > 0 else Decimal("0")
    total = sum((d.precio_unitario * c for d, c in partes), Decimal("0")) + envase
    filas = _normalizar_pagos(pagos, metodo_pago, monto_recibido, total)
    cobro = _crear_cobro(venta, fecha, partes, envase, filas, usuario_id, usuario_nombre)
    _recalcular(venta)
    return venta, cobro


@transaction.atomic
def anular_cobro(*, venta_id, numero, motivo, usuario_id, usuario_nombre,
                 quitar_productos=False, franquicia_id=None):
    """
    Anula UN cobro de una orden (no la borra). Sus productos vuelven a quedar pendientes y la
    orden se reabre. Con ``quitar_productos`` esos productos también salen de la orden y el
    stock se repone (el cliente no los quería).
    """
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ValidationError({"motivo": "Indica el motivo de la anulación."})

    qs = Venta.objects.select_for_update().filter(pk=venta_id)
    if franquicia_id is not None:
        qs = qs.filter(franquicia_id=franquicia_id)
    venta = qs.first()
    if venta is None:
        raise NotFound("Orden no encontrada.")
    if venta.anulada:
        raise ValidationError({"detail": "Esta orden está anulada."})
    cobro = venta.cobros.select_for_update().filter(numero=numero).first()
    if cobro is None:
        raise NotFound("Cobro no encontrado.")
    if cobro.anulado:
        raise ValidationError({"detail": "Este cobro ya está anulado."})

    cobro.anulado = True
    cobro.anulado_en = timezone.now()
    cobro.anulado_por_nombre = usuario_nombre or ""
    cobro.motivo_anulacion = motivo[:255]
    cobro.save(update_fields=["anulado", "anulado_en", "anulado_por_nombre",
                              "motivo_anulacion", "actualizado_en"])

    quitados = []
    if quitar_productos:
        items = list(cobro.items.select_related("item", "detalle"))
        restante = sum(d.cantidad for d in venta.detalles.all()) - sum(
            i.cantidad for i in items if i.detalle_id
        )
        if restante <= 0:
            raise ValidationError(
                {"detail": "No queda ningún producto en la orden: anula la orden completa."}
            )
        consumo = {}
        for ci in items:
            d = ci.detalle
            if d is None:
                continue
            for receta in ci.item.receta.all():
                consumo[receta.materia_prima_id] = consumo.get(
                    receta.materia_prima_id, Decimal("0")
                ) + receta.cantidad * ci.cantidad
            d.cantidad -= ci.cantidad
            d.subtotal -= ci.precio_unitario * ci.cantidad
            venta.monto_total -= ci.precio_unitario * ci.cantidad
            quitados.append({"nombre": ci.item.nombre, "cantidad": ci.cantidad})
            if d.cantidad <= 0:
                d.delete()  # el CobroItem conserva su copia (detalle queda en NULL)
            else:
                d.save(update_fields=["cantidad", "subtotal", "actualizado_en"])
        _reponer_stock(venta, consumo, f"Cobro #{numero} anulado en la orden #{venta.numero_orden or venta.id}")

    _recalcular(venta)

    RegistroAuditoria.objects.create(
        franquicia_id=venta.franquicia_id,
        accion="COBRO_ANULADO",
        entidad="venta",
        entidad_id=venta.id,
        usuario_id=str(usuario_id or ""),
        usuario_nombre=usuario_nombre or "",
        detalle={
            "numero_orden": venta.numero_orden or venta.id,
            "cobro": numero,
            "monto": str(cobro.total),
            "pagos": [{"metodo": p.metodo, "monto": str(p.monto)} for p in cobro.pagos.all()],
            "productos": [{"nombre": i.item.nombre, "cantidad": i.cantidad}
                          for i in cobro.items.select_related("item")],
            "quitar_productos": bool(quitar_productos),
            "motivo": motivo,
        },
    )
    return venta, cobro


def _alertar_stock_bajo(franquicia_id, inventarios_bajos):
    fr = Franquicia.objects.filter(pk=franquicia_id).first()
    if not fr:
        return
    detalle = "; ".join(
        f"{i.materia_prima.nombre}: {i.cantidad_actual} {i.materia_prima.unidad.lower()}"
        for i in inventarios_bajos
    )
    enviar_alerta_stock(fr.email, fr.nombre, detalle)


@transaction.atomic
def anular_venta(*, venta_id, motivo, usuario_id, usuario_nombre, franquicia_id=None):
    """
    Anula una orden errónea. NO la borra: queda marcada (quién, cuándo, por qué), se
    repone el stock que consumió y se deja una "foto" en la auditoría. Las órdenes
    anuladas no cuentan en los reportes.
    """
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ValidationError({"motivo": "Indica el motivo de la anulación."})

    qs = Venta.objects.select_for_update().filter(pk=venta_id)
    if franquicia_id is not None:
        qs = qs.filter(franquicia_id=franquicia_id)
    venta = qs.first()
    if venta is None:
        raise NotFound("Orden no encontrada.")
    if venta.anulada:
        raise ValidationError({"detail": "Esta orden ya está anulada."})

    numero = venta.numero_orden or venta.id

    # Reponer el stock que la orden aún tiene descontado (salidas menos lo ya devuelto).
    neto = {}
    for mov in venta.movimientos.all():
        signo = 1 if mov.tipo == MovimientoInventario.Tipo.SALIDA else -1
        neto[mov.materia_prima_id] = neto.get(mov.materia_prima_id, Decimal("0")) + signo * mov.cantidad
    _reponer_stock(venta, neto, f"Anulación de la orden #{numero}")

    venta.anulada = True
    venta.anulada_en = timezone.now()
    venta.anulada_por_id = str(usuario_id or "")
    venta.anulada_por_nombre = usuario_nombre or ""
    venta.motivo_anulacion = motivo[:255]
    venta.save(
        update_fields=[
            "anulada", "anulada_en", "anulada_por_id", "anulada_por_nombre",
            "motivo_anulacion", "actualizado_en",
        ]
    )

    RegistroAuditoria.objects.create(
        franquicia_id=venta.franquicia_id,
        accion="VENTA_ANULADA",
        entidad="venta",
        entidad_id=venta.id,
        usuario_id=str(usuario_id or ""),
        usuario_nombre=usuario_nombre or "",
        detalle={
            "numero_orden": numero,
            "monto_total": str(venta.monto_total),
            "metodo_pago": venta.metodo_pago,
            "pagos": [
                {"metodo": p.metodo, "monto": str(p.monto)}
                for p in venta.pagos.filter(cobro__anulado=False)
            ],
            "tipo_entrega": venta.tipo_entrega,
            "mesa": venta.mesa,
            "fecha_venta": str(venta.fecha_venta),
            "vendedor": venta.vendedor_nombre,
            "motivo": motivo,
            "items": [
                {"nombre": d.item.nombre, "cantidad": d.cantidad, "subtotal": str(d.subtotal)}
                for d in venta.detalles.select_related("item")
            ],
        },
    )
    return venta
