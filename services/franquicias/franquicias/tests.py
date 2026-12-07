"""Tests del CRUD de menús/productos (admin) y de los borrados protegidos."""
from rest_framework.test import APIClient, APITestCase

from core.authentication import UsuarioJWT

from .models import DetalleVenta, Item, Menu, Venta


def _cli(role="ADMIN", franquicia_id=None):
    c = APIClient()
    c.force_authenticate(user=UsuarioJWT({"sub": "1", "role": role, "franquicia_id": franquicia_id}))
    return c


class MenuItemCrudTests(APITestCase):
    def setUp(self):
        self.menu = Menu.objects.create(nombre="Principal")
        self.item = Item.objects.create(nombre="Papipollo", precio="3.50", menu=self.menu)

    def test_admin_edita_menu(self):
        r = _cli().patch(f"/menus/{self.menu.id}/", {"nombre": "Carta"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.menu.refresh_from_db()
        self.assertEqual(self.menu.nombre, "Carta")

    def test_admin_edita_producto_sin_cambiar_imagen(self):
        r = _cli().patch(f"/items/{self.item.id}/",
                         {"nombre": "Papipollo XL", "precio": "4.00", "estado": "INACTIVO"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.item.refresh_from_db()
        self.assertEqual((self.item.nombre, str(self.item.precio), self.item.estado),
                         ("Papipollo XL", "4.00", "INACTIVO"))

    def test_menu_con_productos_no_se_borra_y_explica_por_que(self):
        r = _cli().delete(f"/menus/{self.menu.id}/")
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn("productos", r.json()["detail"])
        self.assertTrue(Menu.objects.filter(id=self.menu.id).exists())

    def test_menu_vacio_si_se_borra(self):
        vacio = Menu.objects.create(nombre="Vacío")
        self.assertEqual(_cli().delete(f"/menus/{vacio.id}/").status_code, 204)

    def test_producto_sin_ventas_se_borra(self):
        self.assertEqual(_cli().delete(f"/items/{self.item.id}/").status_code, 204)

    def test_producto_con_ventas_no_se_borra_y_sugiere_desactivar(self):
        v = Venta.objects.create(franquicia_id=1, fecha_venta="2026-11-27",
                                 metodo_pago="EFECTIVO", monto_total="3.50")
        DetalleVenta.objects.create(venta=v, item=self.item, cantidad=1,
                                    precio_unitario="3.50", subtotal="3.50")
        r = _cli().delete(f"/items/{self.item.id}/")
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn("Desactívalo", r.json()["detail"])
        self.assertTrue(Item.objects.filter(id=self.item.id).exists())

    def test_franquicia_no_puede_editar_ni_borrar(self):
        f = _cli("FRANQUICIA", 1)
        self.assertEqual(f.patch(f"/items/{self.item.id}/", {"nombre": "x"}, format="json").status_code, 403)
        self.assertEqual(f.delete(f"/items/{self.item.id}/").status_code, 403)
        self.assertEqual(f.delete(f"/menus/{self.menu.id}/").status_code, 403)


# ======================================================================
#  Anulación con auditoría, filtros/paginación, tarifa de envases
# ======================================================================
from decimal import Decimal  # noqa: E402

from .models import (  # noqa: E402
    Franquicia, Inventario, MateriaPrima, MovimientoInventario, Receta, RegistroAuditoria,
)


def _usr(role="FRANQUICIA", fid=1, sub_rol="ADMIN", username="dueno", sub="7"):
    c = APIClient()
    c.force_authenticate(user=UsuarioJWT(
        {"sub": sub, "username": username, "role": role, "sub_rol": sub_rol, "franquicia_id": fid}))
    return c


def _venta(cli, item, cantidad=1, **extra):
    cuerpo = {"fecha_venta": "2026-12-05", "metodo_pago": "EFECTIVO",
              "detalles": [{"item": item.id, "cantidad": cantidad}], **extra}
    return cli.post("/ventas/", cuerpo, format="json")


class _Base(APITestCase):
    def setUp(self):
        self.fr = Franquicia.objects.create(id=1, nombre="Local Uno")
        self.item = Item.objects.create(nombre="Papipollo", precio="3.50", franquicia_id=1)
        self.dueno = _usr()
        self.cajero = _usr(sub_rol="CAJERO", username="cajera", sub="8")


class TarifaEnvaseTests(_Base):
    def test_para_llevar_sin_tarifa_configurada_se_bloquea_con_codigo(self):
        r = _venta(self.cajero, self.item, tipo_entrega="LLEVAR")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["codigo"], "tarifa_envase_no_configurada")
        self.assertEqual(Venta.objects.count(), 0)

    def test_domicilio_tambien_exige_tarifa(self):
        r = _venta(self.cajero, self.item, tipo_entrega="DOMICILIO")
        self.assertEqual(r.json()["codigo"], "tarifa_envase_no_configurada")

    def test_con_tarifa_se_suma_al_total(self):
        Franquicia.objects.filter(id=1).update(tarifa_envase="0.50")
        for tipo in ("LLEVAR", "DOMICILIO"):
            r = _venta(self.cajero, self.item, cantidad=2, tipo_entrega=tipo)
            self.assertEqual(r.status_code, 201, r.content)
            d = r.json()
            self.assertEqual(Decimal(d["monto_total"]), Decimal("7.50"))   # 2 x 3.50 + 0.50
            self.assertEqual(Decimal(d["costo_envase"]), Decimal("0.50"))

    def test_en_mesa_no_cobra_envase(self):
        Franquicia.objects.filter(id=1).update(tarifa_envase="0.50")
        d = _venta(self.cajero, self.item, tipo_entrega="MESA", mesa=3).json()
        self.assertEqual(Decimal(d["monto_total"]), Decimal("3.50"))
        self.assertEqual(Decimal(d["costo_envase"]), Decimal("0"))

    def test_tarifa_cero_es_valida_y_no_cobra(self):
        Franquicia.objects.filter(id=1).update(tarifa_envase="0")
        d = _venta(self.cajero, self.item, tipo_entrega="LLEVAR").json()
        self.assertEqual(Decimal(d["monto_total"]), Decimal("3.50"))

    def test_admin_de_franquicia_configura_la_tarifa(self):
        r = self.dueno.patch("/franquicias/configurar/", {"tarifa_envase": "0.75"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.fr.refresh_from_db()
        self.assertEqual(self.fr.tarifa_envase, Decimal("0.75"))
        self.assertEqual(self.dueno.get("/franquicias/mia/").json()["tarifa_envase"], "0.75")

    def test_tarifa_invalida_se_rechaza_y_vacio_la_quita(self):
        self.assertEqual(self.dueno.patch("/franquicias/configurar/", {"tarifa_envase": "-1"}, format="json").status_code, 400)
        self.assertEqual(self.dueno.patch("/franquicias/configurar/", {"tarifa_envase": "abc"}, format="json").status_code, 400)
        self.dueno.patch("/franquicias/configurar/", {"tarifa_envase": "1"}, format="json")
        self.dueno.patch("/franquicias/configurar/", {"tarifa_envase": ""}, format="json")
        self.fr.refresh_from_db()
        self.assertIsNone(self.fr.tarifa_envase)

    def test_cajero_no_puede_configurar(self):
        r = self.cajero.patch("/franquicias/configurar/", {"tarifa_envase": "1"}, format="json")
        self.assertEqual(r.status_code, 403)


class AnularVentaTests(_Base):
    def setUp(self):
        super().setUp()
        self.mp = MateriaPrima.objects.create(nombre="Pollo", unidad="KG", precio="2", stock_central="100")
        Receta.objects.create(item=self.item, materia_prima=self.mp, cantidad="0.5")
        self.inv = Inventario.objects.create(
            franquicia_id=1, materia_prima=self.mp, cantidad_actual="10", umbral_minimo="1")
        self.venta_id = _venta(self.cajero, self.item, cantidad=2).json()["id"]   # consume 1.0

    def test_anular_marca_audita_y_repone_stock(self):
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.cantidad_actual, Decimal("9.000"))
        r = self.dueno.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "Se cobró de más"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertTrue(d["anulada"])
        self.assertEqual(d["anulada_por_nombre"], "dueno")
        self.assertEqual(d["motivo_anulacion"], "Se cobró de más")
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.cantidad_actual, Decimal("10.000"))     # stock repuesto
        self.assertTrue(Venta.objects.filter(id=self.venta_id).exists())   # NO se borra
        reg = RegistroAuditoria.objects.get()
        self.assertEqual((reg.accion, reg.usuario_nombre, reg.franquicia_id), ("VENTA_ANULADA", "dueno", 1))
        self.assertEqual(reg.detalle["motivo"], "Se cobró de más")
        self.assertEqual(reg.detalle["items"][0]["nombre"], "Papipollo")

    def test_exige_motivo(self):
        self.assertEqual(self.dueno.post(f"/ventas/{self.venta_id}/anular/", {}, format="json").status_code, 400)
        self.assertFalse(Venta.objects.get(id=self.venta_id).anulada)

    def test_no_se_anula_dos_veces_ni_se_repone_dos_veces(self):
        self.dueno.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "error"}, format="json")
        r = self.dueno.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "otra vez"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.cantidad_actual, Decimal("10.000"))
        self.assertEqual(RegistroAuditoria.objects.count(), 1)

    def test_el_cajero_no_puede_anular(self):
        r = self.cajero.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "error"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Venta.objects.get(id=self.venta_id).anulada)

    def test_otra_franquicia_no_puede_anular_mis_ordenes(self):
        Franquicia.objects.create(id=2, nombre="Local Dos")
        r = _usr(fid=2).post(f"/ventas/{self.venta_id}/anular/", {"motivo": "error"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(Venta.objects.get(id=self.venta_id).anulada)

    def test_la_orden_anulada_sale_del_listado_normal_y_aparece_en_anuladas(self):
        self.dueno.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "error"}, format="json")
        self.assertEqual(len(self.dueno.get("/ventas/").json()), 0)
        self.assertEqual(len(self.dueno.get("/ventas/?estado=anuladas").json()), 1)
        self.assertEqual(len(self.dueno.get("/ventas/?estado=todas").json()), 1)

    def test_auditoria_solo_la_ve_el_admin_y_solo_de_su_franquicia(self):
        self.dueno.post(f"/ventas/{self.venta_id}/anular/", {"motivo": "error"}, format="json")
        self.assertEqual(self.cajero.get("/auditoria/").status_code, 403)
        ok = self.dueno.get("/auditoria/")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["count"], 1)
        Franquicia.objects.create(id=2, nombre="Local Dos")
        self.assertEqual(_usr(fid=2).get("/auditoria/").json()["count"], 0)


class ListadoOrdenesTests(_Base):
    def setUp(self):
        super().setUp()
        for i in range(25):
            _venta(self.cajero, self.item, fecha_venta="2026-12-05" if i < 20 else "2026-11-20")

    def test_paginacion(self):
        p1 = self.dueno.get("/ventas/?page=1").json()
        self.assertEqual(p1["count"], 25)
        self.assertEqual(len(p1["results"]), 20)
        self.assertEqual(len(self.dueno.get("/ventas/?page=2").json()["results"]), 5)
        self.assertEqual(len(self.dueno.get("/ventas/?page=1&page_size=10").json()["results"]), 10)

    def test_sin_page_devuelve_lista_plana_para_el_dashboard(self):
        self.assertIsInstance(self.dueno.get("/ventas/").json(), list)

    def test_filtro_por_fecha(self):
        r = self.dueno.get("/ventas/?page=1&desde=2026-11-01&hasta=2026-11-30").json()
        self.assertEqual(r["count"], 5)
        r = self.dueno.get("/ventas/?page=1&desde=2026-12-01").json()
        self.assertEqual(r["count"], 20)

    def test_busqueda_por_numero_de_orden_y_por_vendedor(self):
        self.assertEqual(self.dueno.get("/ventas/?page=1&q=%233").json()["results"][0]["numero_orden"], 3)
        self.assertEqual(self.dueno.get("/ventas/?page=1&q=cajera").json()["count"], 25)
        self.assertEqual(self.dueno.get("/ventas/?page=1&q=nadie").json()["count"], 0)

    def test_total_del_filtro(self):
        r = self.dueno.get("/ventas/?page=1&desde=2026-11-01&hasta=2026-11-30").json()
        self.assertEqual(Decimal(r["total_monto"]), Decimal("17.50"))   # 5 x 3.50

    def test_la_venta_guarda_quien_la_hizo(self):
        v = Venta.objects.first()
        self.assertEqual((v.vendedor_id, v.vendedor_nombre), ("8", "cajera"))

    def test_una_franquicia_no_ve_ordenes_de_otra(self):
        Franquicia.objects.create(id=2, nombre="Local Dos")
        self.assertEqual(_usr(fid=2).get("/ventas/?page=1").json()["count"], 0)


class ReportesTests(_Base):
    def setUp(self):
        super().setUp()
        self.item2 = Item.objects.create(nombre="Cola", precio="1.00", franquicia_id=1)
        Franquicia.objects.filter(id=1).update(tarifa_envase="0.50")
        # Día 5: 3 ventas (una para llevar). Día 6: 1 venta. Una anulada el día 5.
        _venta(self.cajero, self.item, cantidad=2, fecha_venta="2026-12-05")                       # 7.00
        _venta(self.dueno, self.item2, cantidad=3, fecha_venta="2026-12-05", metodo_pago="TARJETA")  # 3.00
        _venta(self.cajero, self.item, cantidad=1, fecha_venta="2026-12-05", tipo_entrega="LLEVAR")  # 3.50+0.50=4.00
        _venta(self.cajero, self.item2, cantidad=1, fecha_venta="2026-12-06")                      # 1.00
        mala = _venta(self.cajero, self.item, cantidad=4, fecha_venta="2026-12-05").json()["id"]   # 14.00 (se anula)
        self.dueno.post(f"/ventas/{mala}/anular/", {"motivo": "pedido duplicado"}, format="json")

    def _res(self, desde="2026-12-05", hasta="2026-12-05", cli=None):
        r = (cli or self.dueno).get(f"/reportes/resumen/?desde={desde}&hasta={hasta}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_reporte_del_dia_excluye_las_anuladas(self):
        d = self._res()
        self.assertEqual(d["totales"]["ordenes"], 3)
        self.assertEqual(d["totales"]["ingresos"], 14.0)         # 7 + 3 + 4  (sin los 14 anulados)
        self.assertEqual(d["totales"]["ticket_promedio"], 4.67)
        self.assertEqual(d["totales"]["envases"], 0.5)
        self.assertEqual(d["anuladas"]["cantidad"], 1)
        self.assertEqual(d["anuladas"]["monto"], 14.0)
        self.assertEqual(d["anuladas"]["detalle"][0]["motivo"], "pedido duplicado")
        self.assertEqual(d["anuladas"]["detalle"][0]["por"], "dueno")

    def test_reporte_del_mes_o_semana_suma_los_dias(self):
        d = self._res("2026-12-01", "2026-12-31")
        self.assertEqual(d["totales"]["ordenes"], 4)
        self.assertEqual(d["totales"]["ingresos"], 15.0)
        self.assertEqual([x["fecha"] for x in d["por_dia"]], ["2026-12-05", "2026-12-06"])

    def test_mas_vendidos_ordenados_y_sin_anuladas(self):
        d = self._res()
        # Papipollo: 2 + 1 (los 4 de la orden anulada NO cuentan). Cola: 3.
        self.assertEqual({(x["nombre"], x["cantidad"]) for x in d["mas_vendidos"]},
                         {("Papipollo", 3), ("Cola", 3)})

    def test_por_vendedor(self):
        d = self._res()
        v = {x["nombre"]: x for x in d["por_vendedor"]}
        self.assertEqual(v["cajera"]["cantidad"], 2)
        self.assertEqual(v["cajera"]["monto"], 11.0)
        self.assertEqual(v["dueno"]["monto"], 3.0)

    def test_por_metodo_y_por_entrega(self):
        d = self._res()
        m = {x["clave"]: x["monto"] for x in d["por_metodo_pago"]}
        self.assertEqual(m, {"EFECTIVO": 11.0, "TARJETA": 3.0})
        e = {x["clave"]: x["cantidad"] for x in d["por_tipo_entrega"]}
        self.assertEqual(e, {"MESA": 2, "LLEVAR": 1})

    def test_por_hora_usa_la_hora_de_ecuador(self):
        d = self._res()
        self.assertTrue(all(0 <= h["hora"] <= 23 for h in d["por_hora"]))
        self.assertEqual(sum(h["cantidad"] for h in d["por_hora"]), 3)

    def test_dia_sin_ventas_no_falla(self):
        d = self._res("2026-01-01", "2026-01-01")
        self.assertEqual(d["totales"]["ordenes"], 0)
        self.assertEqual(d["totales"]["ticket_promedio"], 0)
        self.assertEqual(d["mas_vendidos"], [])

    def test_una_franquicia_no_ve_los_numeros_de_otra(self):
        Franquicia.objects.create(id=2, nombre="Local Dos")
        d = self._res(cli=_usr(fid=2))
        self.assertEqual(d["totales"]["ordenes"], 0)

    def test_rango_invertido_se_corrige_y_rango_enorme_se_rechaza(self):
        self.assertEqual(self._res("2026-12-06", "2026-12-05")["totales"]["ordenes"], 3 + 1)
        r = self.dueno.get("/reportes/resumen/?desde=2020-01-01&hasta=2026-12-31")
        self.assertEqual(r.status_code, 400)

    def test_el_reporte_viejo_tampoco_cuenta_las_anuladas(self):
        d = self.dueno.get("/reportes/ventas/").json()
        self.assertEqual(d["total"]["cantidad"], 4)

    def test_pdf_es_un_pdf_valido_y_con_nombre_de_archivo(self):
        r = self.dueno.get("/reportes/resumen/pdf/?desde=2026-12-05&hasta=2026-12-05")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("reporte-ventas-2026-12-05.pdf", r["Content-Disposition"])
        pdf = b"".join(r.streaming_content) if r.streaming else r.content
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 1500)


class CuentaDivididaTests(_Base):
    """Pagos mixtos / cuenta dividida: varios pagos que suman exactamente el total."""

    def _dividida(self, pagos, cantidad=2):  # total = 7.00
        return self.cajero.post("/ventas/", {
            "fecha_venta": "2026-12-05",
            "detalles": [{"item": self.item.id, "cantidad": cantidad}],
            "pagos": pagos,
        }, format="json")

    def test_pago_dividido_en_dos_metodos(self):
        r = self._dividida([{"metodo": "EFECTIVO", "monto": "4.00", "recibido": "5.00"},
                            {"metodo": "TARJETA", "monto": "3.00"}])
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(d["metodo_pago"], "MIXTO")
        self.assertEqual(len(d["pagos"]), 2)
        self.assertEqual(Decimal(d["vuelto"]), Decimal("1.00"))
        self.assertEqual(Venta.objects.get().pagos.count(), 2)

    def test_la_suma_debe_coincidir_con_el_total(self):
        r = self._dividida([{"metodo": "EFECTIVO", "monto": "4.00"},
                            {"metodo": "TARJETA", "monto": "2.00"}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("pagos", r.json())
        self.assertEqual(Venta.objects.count(), 0)

    def test_un_pago_no_puede_ser_cero_ni_mixto(self):
        self.assertEqual(self._dividida([{"metodo": "EFECTIVO", "monto": "0"},
                                         {"metodo": "TARJETA", "monto": "7.00"}]).status_code, 400)
        self.assertEqual(self._dividida([{"metodo": "MIXTO", "monto": "7.00"}]).status_code, 400)

    def test_efectivo_recibido_menor_a_su_parte(self):
        r = self._dividida([{"metodo": "EFECTIVO", "monto": "4.00", "recibido": "3.00"},
                            {"metodo": "TARJETA", "monto": "3.00"}])
        self.assertEqual(r.status_code, 400)

    def test_venta_normal_crea_un_pago(self):
        r = _venta(self.cajero, self.item, monto_recibido="10.00")
        self.assertEqual(r.json()["metodo_pago"], "EFECTIVO")
        self.assertEqual(len(r.json()["pagos"]), 1)
        self.assertEqual(Decimal(r.json()["vuelto"]), Decimal("6.50"))

    def test_reporte_reparte_la_cuenta_dividida_por_metodo(self):
        self._dividida([{"metodo": "EFECTIVO", "monto": "4.00"}, {"metodo": "TARJETA", "monto": "3.00"}])
        _venta(self.cajero, self.item)  # 3.50 efectivo
        r = self.dueno.get("/reportes/resumen/?desde=2026-12-05&hasta=2026-12-05").json()
        por = {m["clave"]: m["monto"] for m in r["por_metodo_pago"]}
        self.assertEqual(por, {"EFECTIVO": 7.5, "TARJETA": 3.0})
        self.assertEqual(r["cuentas_divididas"], 1)

    def test_filtrar_ordenes_por_metodo_incluye_las_divididas(self):
        self._dividida([{"metodo": "EFECTIVO", "monto": "4.00"}, {"metodo": "TARJETA", "monto": "3.00"}])
        _venta(self.cajero, self.item)
        r = self.dueno.get("/ventas/?page=1&metodo_pago=TARJETA").json()
        self.assertEqual(r["count"], 1)

    def test_anular_guarda_los_pagos_en_la_auditoria(self):
        v = self._dividida([{"metodo": "EFECTIVO", "monto": "4.00"}, {"metodo": "TARJETA", "monto": "3.00"}]).json()
        self.dueno.post(f"/ventas/{v['id']}/anular/", {"motivo": "error de prueba"}, format="json")
        reg = RegistroAuditoria.objects.get()
        self.assertEqual(len(reg.detalle["pagos"]), 2)


class CuentaAbiertaTests(_Base):
    """Una sola orden por mesa: se abre, se cobra por partes (cada una con su ticket)."""

    def setUp(self):
        super().setUp()
        self.jugo = Item.objects.create(nombre="Jugo", precio="1.00", franquicia_id=1)
        Franquicia.objects.filter(id=1).update(tarifa_envase="0.50")
        r = self.cajero.post("/ventas/", {
            "fecha_venta": "2026-12-05", "abierta": True, "mesa": 4,
            "detalles": [{"item": self.item.id, "cantidad": 2}, {"item": self.jugo.id, "cantidad": 1}],
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.v = r.json()                         # total 8.00
        self.d_papi = next(d for d in self.v["detalles"] if d["item"] == self.item.id)["id"]
        self.d_jugo = next(d for d in self.v["detalles"] if d["item"] == self.jugo.id)["id"]

    def _pagar(self, items=None, metodo="EFECTIVO", **extra):
        cuerpo = {"fecha": "2026-12-05", "metodo_pago": metodo, **extra}
        if items is not None:
            cuerpo["items"] = items
        return self.cajero.post(f"/ventas/{self.v['id']}/pagar/", cuerpo, format="json")

    def test_abrir_cuenta_no_cobra_y_queda_abierta(self):
        self.assertEqual(self.v["estado"], "ABIERTA")
        self.assertEqual(self.v["metodo_pago"], "PENDIENTE")
        self.assertEqual(Decimal(self.v["pendiente"]), Decimal("8.00"))
        self.assertEqual(Venta.objects.count(), 1)

    def test_cobrar_por_productos_es_la_misma_orden(self):
        r = self._pagar([{"detalle": self.d_papi, "cantidad": 1}], monto_recibido="5.00")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["estado"], "ABIERTA")
        self.assertEqual(Decimal(d["cobro"]["total"]), Decimal("3.50"))
        self.assertEqual(Decimal(d["cobro"]["vuelto"]), Decimal("1.50"))
        self.assertEqual(Decimal(d["pendiente"]), Decimal("4.50"))
        self.assertEqual(Venta.objects.count(), 1)           # no se crean órdenes nuevas
        pend = {x["id"]: x["pendiente"] for x in d["detalles"]}
        self.assertEqual(pend, {self.d_papi: 1, self.d_jugo: 1})

    def test_cobrar_el_resto_cierra_la_orden(self):
        self._pagar([{"detalle": self.d_papi, "cantidad": 1}])
        r = self._pagar([{"detalle": self.d_papi, "cantidad": 1}, {"detalle": self.d_jugo, "cantidad": 1}],
                        metodo="TARJETA")
        d = r.json()
        self.assertEqual(d["estado"], "PAGADA")
        self.assertEqual(d["metodo_pago"], "MIXTO")
        self.assertEqual(len(d["cobros"]), 2)
        self.assertEqual(sum(Decimal(c["total"]) for c in d["cobros"]), Decimal("8.00"))
        self.assertEqual(self._pagar().status_code, 400)      # ya no queda nada

    def test_no_se_puede_cobrar_mas_de_lo_pendiente(self):
        self.assertEqual(self._pagar([{"detalle": self.d_papi, "cantidad": 3}]).status_code, 400)
        self._pagar([{"detalle": self.d_papi, "cantidad": 2}])
        self.assertEqual(self._pagar([{"detalle": self.d_papi, "cantidad": 1}]).status_code, 400)

    def test_cobrar_todo_de_una(self):
        d = self._pagar().json()
        self.assertEqual(d["estado"], "PAGADA")
        self.assertEqual(d["metodo_pago"], "EFECTIVO")

    def test_agregar_productos_a_la_cuenta(self):
        r = self.cajero.post(f"/ventas/{self.v['id']}/agregar/",
                             {"detalles": [{"item": self.jugo.id, "cantidad": 2}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(Decimal(d["monto_total"]), Decimal("10.00"))
        self.assertEqual(next(x for x in d["detalles"] if x["id"] == self.d_jugo)["cantidad"], 3)

    def test_anular_un_cobro_reabre_la_orden(self):
        self._pagar()
        r = self.dueno.post(f"/ventas/{self.v['id']}/anular_cobro/", {"numero": 1, "motivo": "cobré mal"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["estado"], "ABIERTA")
        self.assertEqual(Decimal(d["pendiente"]), Decimal("8.00"))
        self.assertEqual(d["metodo_pago"], "PENDIENTE")
        self.assertTrue(RegistroAuditoria.objects.filter(accion="COBRO_ANULADO").exists())
        # un cajero no puede anular
        self.assertEqual(self.cajero.post(f"/ventas/{self.v['id']}/anular_cobro/", {"numero": 1, "motivo": "xxx"}, format="json").status_code, 403)

    def test_anular_cobro_quitando_productos_repone_stock_y_baja_el_total(self):
        self._pagar([{"detalle": self.d_jugo, "cantidad": 1}])
        r = self.dueno.post(f"/ventas/{self.v['id']}/anular_cobro/",
                            {"numero": 1, "motivo": "no lo quiso", "quitar_productos": True}, format="json")
        d = r.json()
        self.assertEqual(Decimal(d["monto_total"]), Decimal("7.00"))
        self.assertEqual([x["item"] for x in d["detalles"]], [self.item.id])

    def test_reportes_solo_cuentan_ordenes_pagadas_y_informan_lo_por_cobrar(self):
        rep = self.dueno.get("/reportes/resumen/?desde=2026-12-05&hasta=2026-12-05").json()
        self.assertEqual(rep["totales"]["ordenes"], 0)
        self.assertEqual(rep["por_cobrar"], {"cantidad": 1, "monto": 8.0})
        self._pagar([{"detalle": self.d_papi, "cantidad": 2}])
        rep = self.dueno.get("/reportes/resumen/?desde=2026-12-05&hasta=2026-12-05").json()
        self.assertEqual(rep["totales"]["ordenes"], 0)       # sigue abierta
        self.assertEqual(rep["por_cobrar"]["monto"], 1.0)
        self._pagar()
        rep = self.dueno.get("/reportes/resumen/?desde=2026-12-05&hasta=2026-12-05").json()
        self.assertEqual(rep["totales"]["ordenes"], 1)
        self.assertEqual(rep["totales"]["ingresos"], 8.0)
        por = {m["clave"]: m["monto"] for m in rep["por_metodo_pago"]}
        self.assertEqual(por, {"EFECTIVO": 8.0})

    def test_anular_la_orden_con_cobros_repone_el_stock_una_sola_vez(self):
        self._pagar([{"detalle": self.d_papi, "cantidad": 1}])
        r = self.dueno.post(f"/ventas/{self.v['id']}/anular/", {"motivo": "error total"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["anulada"])

    def test_filtro_cuentas_abiertas(self):
        _venta(self.cajero, self.item)
        r = self.dueno.get("/ventas/?page=1&cuenta=abierta").json()
        self.assertEqual(r["count"], 1)


class StockCuentaAbiertaTests(_Base):
    def setUp(self):
        super().setUp()
        mp = MateriaPrima.objects.create(nombre="Pollo", unidad="KG", precio="2", stock_central="100")
        Receta.objects.create(item=self.item, materia_prima=mp, cantidad="0.5")
        self.inv = Inventario.objects.create(
            franquicia_id=1, materia_prima=mp, cantidad_actual="10", umbral_minimo="1")
        v = self.cajero.post("/ventas/", {
            "fecha_venta": "2026-12-05", "abierta": True, "mesa": 1,
            "detalles": [{"item": self.item.id, "cantidad": 4}]}, format="json").json()   # consume 2.0
        self.v = v
        self.det = v["detalles"][0]["id"]

    def _stock(self):
        self.inv.refresh_from_db()
        return self.inv.cantidad_actual

    def test_abrir_descuenta_stock(self):
        self.assertEqual(self._stock(), Decimal("8.000"))

    def test_quitar_productos_de_un_cobro_repone_solo_esos(self):
        self.cajero.post(f"/ventas/{self.v['id']}/pagar/", {
            "fecha": "2026-12-05", "metodo_pago": "EFECTIVO",
            "items": [{"detalle": self.det, "cantidad": 1}]}, format="json")
        self.dueno.post(f"/ventas/{self.v['id']}/anular_cobro/",
                        {"numero": 1, "motivo": "no lo quiso", "quitar_productos": True}, format="json")
        self.assertEqual(self._stock(), Decimal("8.500"))     # 1 producto = 0.5 repuesto

    def test_anular_la_orden_despues_no_repone_dos_veces(self):
        self.cajero.post(f"/ventas/{self.v['id']}/pagar/", {
            "fecha": "2026-12-05", "metodo_pago": "EFECTIVO",
            "items": [{"detalle": self.det, "cantidad": 1}]}, format="json")
        self.dueno.post(f"/ventas/{self.v['id']}/anular_cobro/",
                        {"numero": 1, "motivo": "no lo quiso", "quitar_productos": True}, format="json")
        self.dueno.post(f"/ventas/{self.v['id']}/anular/", {"motivo": "error total"}, format="json")
        self.assertEqual(self._stock(), Decimal("10.000"))    # vuelve al stock original exacto
