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
