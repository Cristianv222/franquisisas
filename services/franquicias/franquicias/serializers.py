from rest_framework import serializers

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
    Menu,
    Mesa,
    Pago,
    Receta,
    RegistroAuditoria,
    Solicitud,
    SolicitudInsumo,
    Sucursal,
    Venta,
)

_AUDIT = ["creado_en", "actualizado_en"]


class RelativeImageField(serializers.ImageField):
    """Devuelve la URL relativa (/media/...) en vez de absoluta, para evitar
    problemas de host/puerto detrás de nginx. El navegador la resuelve contra
    el origen actual (y también funciona en producción tras el proxy)."""

    def to_representation(self, value):
        if not value:
            return None
        try:
            return value.url
        except Exception:
            return None


class FranquiciaSerializer(serializers.ModelSerializer):
    logo = RelativeImageField(required=False, allow_null=True)

    class Meta:
        model = Franquicia
        fields = [
            "id", "nombre", "propietario", "identificacion", "telefono", "email",
            "direccion", "ciudad", "logo", "estado", "num_mesas", "tarifa_envase", *_AUDIT,
        ]
        read_only_fields = _AUDIT


class SucursalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sucursal
        fields = ["id", "franquicia", "nombre", "direccion", *_AUDIT]
        read_only_fields = _AUDIT


class MenuSerializer(serializers.ModelSerializer):
    class Meta:
        model = Menu
        fields = ["id", "nombre", "descripcion", "estado", *_AUDIT]
        read_only_fields = _AUDIT


class FranquiciaMenuSerializer(serializers.ModelSerializer):
    class Meta:
        model = FranquiciaMenu
        fields = ["id", "franquicia", "menu", *_AUDIT]
        read_only_fields = _AUDIT


class ItemSerializer(serializers.ModelSerializer):
    imagen = RelativeImageField()

    class Meta:
        model = Item
        fields = [
            "id", "nombre", "descripcion", "precio", "imagen",
            "estado", "menu", "franquicia_id", *_AUDIT,
        ]
        read_only_fields = _AUDIT


class MateriaPrimaSerializer(serializers.ModelSerializer):
    valor = serializers.SerializerMethodField()

    class Meta:
        model = MateriaPrima
        fields = ["id", "nombre", "unidad", "precio", "stock_central", "valor", *_AUDIT]
        read_only_fields = ["stock_central", *_AUDIT]  # el stock solo cambia por compras

    def get_valor(self, obj):
        return str(obj.precio * obj.stock_central)


class RecetaSerializer(serializers.ModelSerializer):
    materia_prima_nombre = serializers.CharField(source="materia_prima.nombre", read_only=True)
    materia_prima_unidad = serializers.CharField(source="materia_prima.unidad", read_only=True)

    class Meta:
        model = Receta
        fields = [
            "id", "item", "materia_prima", "materia_prima_nombre",
            "materia_prima_unidad", "cantidad", *_AUDIT,
        ]
        read_only_fields = _AUDIT


class InventarioSerializer(serializers.ModelSerializer):
    materia_prima_nombre = serializers.CharField(
        source="materia_prima.nombre", read_only=True
    )
    materia_prima_unidad = serializers.CharField(
        source="materia_prima.unidad", read_only=True
    )

    class Meta:
        model = Inventario
        fields = [
            "id", "franquicia_id", "materia_prima", "materia_prima_nombre",
            "materia_prima_unidad", "cantidad_actual", "umbral_minimo", *_AUDIT,
        ]
        read_only_fields = _AUDIT


class ClienteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Cliente
        fields = ["id", "franquicia_id", "cedula", "nombre", "telefono", "email", *_AUDIT]
        read_only_fields = ["franquicia_id", *_AUDIT]


class MesaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Mesa
        fields = ["id", "franquicia_id", "numero", "pos_x", "pos_y", "forma", "capacidad"]
        read_only_fields = ["franquicia_id"]


class DetalleVentaSerializer(serializers.ModelSerializer):
    item_nombre = serializers.CharField(source="item.nombre", read_only=True)

    class Meta:
        model = DetalleVenta
        fields = ["id", "item", "item_nombre", "cantidad", "precio_unitario", "subtotal"]


class LineaVentaSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    cantidad = serializers.IntegerField(min_value=1)


class PagoEntradaSerializer(serializers.Serializer):
    metodo = serializers.ChoiceField(
        choices=[c for c in Venta.MetodoPago.choices if c[0] != "MIXTO"]
    )
    monto = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    recibido = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    referencia = serializers.CharField(max_length=100, required=False, allow_blank=True)


class PagoSerializer(serializers.ModelSerializer):
    cobro_numero = serializers.IntegerField(source="cobro.numero", read_only=True, default=None)
    anulado = serializers.BooleanField(source="cobro.anulado", read_only=True, default=False)

    class Meta:
        model = Pago
        fields = ["id", "metodo", "monto", "recibido", "referencia", "cobro_numero", "anulado"]


def _vuelto(pagos):
    con_recibido = [p for p in pagos if p.recibido is not None]
    if not con_recibido:
        return None
    return str(sum((p.recibido - p.monto for p in con_recibido), 0))


class CobroItemSerializer(serializers.ModelSerializer):
    nombre = serializers.CharField(source="item.nombre", read_only=True)

    class Meta:
        model = CobroItem
        fields = ["nombre", "cantidad", "precio_unitario"]


class CobroSerializer(serializers.ModelSerializer):
    pagos = PagoSerializer(many=True, read_only=True)
    items = CobroItemSerializer(many=True, read_only=True)
    vuelto = serializers.SerializerMethodField()

    class Meta:
        model = Cobro
        fields = [
            "id", "numero", "fecha", "subtotal", "envase", "total", "creado_en",
            "cobrado_por_nombre", "anulado", "anulado_en", "anulado_por_nombre",
            "motivo_anulacion", "pagos", "items", "vuelto",
        ]

    def get_vuelto(self, obj):
        return _vuelto(obj.pagos.all())


class ItemCobroSerializer(serializers.Serializer):
    detalle = serializers.IntegerField()
    cantidad = serializers.IntegerField(min_value=1)


class CobrarSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    items = ItemCobroSerializer(many=True, required=False)  # sin items: todo lo pendiente
    metodo_pago = serializers.ChoiceField(
        choices=[c for c in Venta.MetodoPago.choices if c[0] not in ("MIXTO", "PENDIENTE")],
        required=False,
    )
    monto_recibido = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    pagos = PagoEntradaSerializer(many=True, required=False)

    def validate(self, attrs):
        if not attrs.get("pagos") and not attrs.get("metodo_pago"):
            raise serializers.ValidationError({"metodo_pago": "Indica el método de pago."})
        return attrs


class AgregarItemsSerializer(serializers.Serializer):
    detalles = LineaVentaSerializer(many=True, allow_empty=False)


class AnularCobroSerializer(serializers.Serializer):
    numero = serializers.IntegerField(min_value=1)
    motivo = serializers.CharField(allow_blank=True, required=False)
    quitar_productos = serializers.BooleanField(required=False, default=False)


class CrearVentaSerializer(serializers.Serializer):
    sucursal = serializers.IntegerField(required=False, allow_null=True)
    fecha_venta = serializers.DateField()
    # Con "pagos" (cuenta dividida) metodo_pago es opcional: se deduce de los pagos.
    metodo_pago = serializers.ChoiceField(
        choices=[c for c in Venta.MetodoPago.choices if c[0] not in ("MIXTO", "PENDIENTE")],
        required=False,
    )
    pagos = PagoEntradaSerializer(many=True, required=False)
    franquicia_id = serializers.IntegerField(required=False)  # solo admin
    cliente = serializers.IntegerField(required=False, allow_null=True)
    tipo_entrega = serializers.ChoiceField(
        choices=Venta.TipoEntrega.choices, required=False, default=Venta.TipoEntrega.MESA
    )
    mesa = serializers.IntegerField(required=False, allow_null=True)
    monto_recibido = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    detalles = LineaVentaSerializer(many=True)
    abierta = serializers.BooleanField(required=False, default=False)  # cuenta sin cobrar

    def validate(self, attrs):
        if not attrs.get("abierta") and not attrs.get("pagos") and not attrs.get("metodo_pago"):
            raise serializers.ValidationError({"metodo_pago": "Indica el método de pago."})
        return attrs


class VentaSerializer(serializers.ModelSerializer):
    detalles = serializers.SerializerMethodField()
    cliente_nombre = serializers.SerializerMethodField()
    cliente_cedula = serializers.CharField(source="cliente.cedula", read_only=True, default="")
    vuelto = serializers.SerializerMethodField()
    pagos = PagoSerializer(many=True, read_only=True)
    cobros = CobroSerializer(many=True, read_only=True)
    pendiente = serializers.SerializerMethodField()

    class Meta:
        model = Venta
        fields = [
            "id", "franquicia_id", "numero_orden", "sucursal", "cliente",
            "cliente_nombre", "cliente_cedula", "tipo_entrega", "mesa", "estado",
            "fecha_venta", "metodo_pago", "monto_total", "monto_recibido",
            "vuelto", "pendiente", "pagos", "cobros", "detalles", "creado_en",
            "costo_envase", "vendedor_nombre",
            "anulada", "anulada_en", "anulada_por_nombre", "motivo_anulacion",
        ]

    def _cobros_vigentes(self, obj):
        return [c for c in obj.cobros.all() if not c.anulado]

    def get_detalles(self, obj):
        cobros = list(obj.cobros.all())
        pagado = {}
        for c in cobros:
            if c.anulado:
                continue
            for ci in c.items.all():
                pagado[ci.detalle_id] = pagado.get(ci.detalle_id, 0) + ci.cantidad
        out = []
        for d in obj.detalles.all():
            data = DetalleVentaSerializer(d).data
            # Ventas anteriores a los cobros parciales (sin cobros) y pagadas: todo cobrado.
            cobrado = d.cantidad if (not cobros and obj.estado == "PAGADA") else pagado.get(d.id, 0)
            data["pagado"] = cobrado
            data["pendiente"] = max(d.cantidad - cobrado, 0)
            out.append(data)
        return out

    def get_pendiente(self, obj):
        """Monto que falta por cobrar (0 si la orden está pagada)."""
        if obj.estado == "PAGADA" or obj.anulada:
            return "0.00"
        cobrado = sum((c.total for c in self._cobros_vigentes(obj)), 0)
        return str(obj.monto_total - cobrado)

    def get_cliente_nombre(self, obj):
        return obj.cliente.nombre if obj.cliente else "Consumidor Final"

    def get_vuelto(self, obj):
        vigentes = [p for p in obj.pagos.all() if p.cobro_id is None or not p.cobro.anulado]
        v = _vuelto(vigentes)
        if v is not None:
            return v
        if obj.monto_recibido is not None:
            return str(obj.monto_recibido - obj.monto_total)
        return None


class SolicitudSerializer(serializers.ModelSerializer):
    imagen = RelativeImageField()

    class Meta:
        model = Solicitud
        fields = [
            "id", "franquicia_id", "nombre", "precio", "imagen", "razon",
            "estado", "respuesta_admin", "item_creado", "creado_en",
        ]
        read_only_fields = [
            "franquicia_id", "estado", "respuesta_admin", "item_creado", "creado_en",
        ]


class ResolverSolicitudSerializer(serializers.Serializer):
    aprobar = serializers.BooleanField()
    respuesta_admin = serializers.CharField(required=False, allow_blank=True)


class SolicitudInsumoSerializer(serializers.ModelSerializer):
    materia_prima_nombre = serializers.CharField(
        source="materia_prima.nombre", read_only=True
    )
    materia_prima_unidad = serializers.CharField(
        source="materia_prima.unidad", read_only=True
    )

    class Meta:
        model = SolicitudInsumo
        fields = [
            "id", "franquicia_id", "materia_prima", "materia_prima_nombre",
            "materia_prima_unidad", "cantidad", "razon", "estado",
            "respuesta_admin", "creado_en",
        ]
        read_only_fields = [
            "franquicia_id", "estado", "respuesta_admin", "creado_en",
        ]


class AuditoriaSerializer(serializers.ModelSerializer):
    class Meta:
        model = RegistroAuditoria
        fields = [
            "id", "franquicia_id", "accion", "entidad", "entidad_id",
            "usuario_id", "usuario_nombre", "detalle", "creado_en",
        ]
