import { useEffect, useRef, useState } from "react";
import {
  Receipt, RefreshCw, Utensils, ShoppingBag, Bike, User, Clock, Search, Ban, ShieldAlert,
  UserCheck,
} from "lucide-react";
import { api } from "./api";
import { esAdminFranquicia } from "./auth";
import { Card, Button, Modal, Pill, Paginador, RangoFechas } from "./ui";

const METODO = {
  EFECTIVO: "Efectivo",
  TRANSFERENCIA: "Transferencia",
  DEUNA: "De una (QR)",
  TARJETA: "Tarjeta",
  MIXTO: "Pago dividido",
};
const POR_PAGINA = 18;

const hora = (iso) => {
  try { return new Date(iso).toLocaleString("es-EC", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }); }
  catch { return iso; }
};

// Fecha local (no UTC) en formato YYYY-MM-DD.
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const hoyD = () => new Date();
const haceDias = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d; };
const RANGOS = [
  ["Hoy", () => [ymd(hoyD()), ymd(hoyD())]],
  ["Ayer", () => [ymd(haceDias(1)), ymd(haceDias(1))]],
  ["Últimos 7 días", () => [ymd(haceDias(6)), ymd(hoyD())]],
  ["Este mes", () => { const d = hoyD(); return [ymd(new Date(d.getFullYear(), d.getMonth(), 1)), ymd(d)]; }],
  ["Todo", () => ["", ""]],
];

function entregaLabel(v) {
  if (v.tipo_entrega === "LLEVAR") return { icon: ShoppingBag, txt: "Para llevar" };
  if (v.tipo_entrega === "DOMICILIO") return { icon: Bike, txt: "Domicilio" };
  return { icon: Utensils, txt: v.mesa ? `Mesa ${v.mesa}` : "En mesa" };
}

const FILTROS_INICIALES = { desde: "", hasta: "", q: "", estado: "activas", metodo: "", tipo: "" };

export default function Ordenes() {
  const admin = esAdminFranquicia();
  const [vista, setVista] = useState("ordenes"); // ordenes | auditoria
  const [f, setF] = useState(FILTROS_INICIALES);
  const [buscar, setBuscar] = useState(""); // texto del buscador con retraso (debounce)
  const [pagina, setPagina] = useState(1);
  const [datos, setDatos] = useState({ count: 0, results: [], total_monto: "0" });
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState("");
  const [sel, setSel] = useState(null);

  // Anulación
  const [anulando, setAnulando] = useState(false);
  // Anular un solo cobro (la parte que pagó una persona)
  const [cobroAnular, setCobroAnular] = useState(null);
  const [quitarProd, setQuitarProd] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [errAnular, setErrAnular] = useState("");
  const [enviando, setEnviando] = useState(false);

  // Auditoría
  const [aud, setAud] = useState({ count: 0, results: [] });
  const [pagAud, setPagAud] = useState(1);

  const reqId = useRef(0); // ignora respuestas viejas si el usuario sigue filtrando

  // Retraso del buscador para no consultar en cada tecla.
  useEffect(() => {
    const t = setTimeout(() => { setBuscar(f.q); setPagina(1); }, 350);
    return () => clearTimeout(t);
  }, [f.q]);

  async function cargar() {
    const id = ++reqId.current;
    setCargando(true); setError("");
    const p = new URLSearchParams({ page: pagina, page_size: POR_PAGINA, estado: f.estado === "abiertas" ? "activas" : f.estado });
    if (f.estado === "abiertas") p.set("cuenta", "abierta");
    if (f.desde) p.set("desde", f.desde);
    if (f.hasta) p.set("hasta", f.hasta);
    if (buscar.trim()) p.set("q", buscar.trim());
    if (f.metodo) p.set("metodo_pago", f.metodo);
    if (f.tipo) p.set("tipo_entrega", f.tipo);
    const r = await api.get(`/franquicias/ventas/?${p}`);
    if (id !== reqId.current) return;
    if (r.ok) setDatos(await r.json());
    else if (r.status === 404 && pagina > 1) setPagina(1); // la página quedó fuera de rango
    else setError("No se pudieron cargar las órdenes.");
    setCargando(false);
  }
  useEffect(() => { if (vista === "ordenes") cargar(); }, [vista, pagina, buscar, f.desde, f.hasta, f.estado, f.metodo, f.tipo]);

  async function cargarAuditoria() {
    setCargando(true);
    const r = await api.get(`/franquicias/auditoria/?page=${pagAud}&page_size=15&accion=VENTA_ANULADA`);
    if (r.ok) setAud(await r.json());
    setCargando(false);
  }
  useEffect(() => { if (vista === "auditoria") cargarAuditoria(); }, [vista, pagAud]);

  const cambiar = (campos) => { setF((x) => ({ ...x, ...campos })); setPagina(1); };
  const hayFiltros = f.desde || f.hasta || f.q || f.metodo || f.tipo || f.estado !== "activas";
  const totalPaginas = Math.max(1, Math.ceil(datos.count / POR_PAGINA));
  const totalPagAud = Math.max(1, Math.ceil(aud.count / 15));

  async function anular() {
    setEnviando(true); setErrAnular("");
    const r = await api.post(`/franquicias/ventas/${sel.id}/anular/`, { motivo });
    setEnviando(false);
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      setErrAnular(d.motivo || d.detail || "No se pudo anular la orden.");
      return;
    }
    setAnulando(false); setMotivo(""); setSel(null);
    cargar();
  }

  async function anularCobro() {
    setEnviando(true); setErrAnular("");
    const r = await api.post(`/franquicias/ventas/${sel.id}/anular_cobro/`, {
      numero: cobroAnular.numero, motivo, quitar_productos: quitarProd,
    });
    setEnviando(false);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { setErrAnular(d.motivo || d.detail || "No se pudo anular el cobro."); return; }
    setCobroAnular(null); setMotivo(""); setQuitarProd(false);
    setSel(d);          // la orden ya reabierta
    cargar();
  }

  return (
    <div className="space-y-4">
      {/* Cabecera + pestañas */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-lg bg-sand/50 p-1 text-sm">
          <button onClick={() => setVista("ordenes")} className={`rounded-md px-3 py-1.5 font-medium ${vista === "ordenes" ? "bg-white shadow-sm" : "text-ink/60"}`}>Órdenes</button>
          {admin && <button onClick={() => setVista("auditoria")} className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium ${vista === "auditoria" ? "bg-white shadow-sm" : "text-ink/60"}`}><ShieldAlert size={14} /> Auditoría</button>}
        </div>
        <button onClick={() => (vista === "ordenes" ? cargar() : cargarAuditoria())} className="flex items-center gap-1.5 rounded-lg bg-sand/60 px-3 py-1.5 text-sm text-ink hover:bg-sand"><RefreshCw size={14} /> Actualizar</button>
      </div>

      {vista === "ordenes" && (
        <>
          {/* Filtros */}
          <Card className="space-y-3 p-4">
            <div className="flex flex-wrap items-center gap-2">
              {RANGOS.map(([nombre, calc]) => {
                const [d, h] = calc();
                const activo = f.desde === d && f.hasta === h;
                return <button key={nombre} onClick={() => cambiar({ desde: d, hasta: h })} className={`rounded-full border px-3 py-1 text-xs font-medium ${activo ? "border-brand bg-brand/10 text-brand" : "border-sand text-ink/60 hover:border-brand/40"}`}>{nombre}</button>;
              })}
            </div>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
              <label className="col-span-2 block md:col-span-2">
                <span className="mb-1 block text-xs font-medium text-ink/60">Buscar</span>
                <div className="relative">
                  <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink/40" />
                  <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="N.º de orden, cliente, cédula o vendedor…" className="w-full rounded-lg border border-sand bg-white py-2 pl-8 pr-3 text-sm outline-none focus:border-brand" />
                </div>
              </label>
              <RangoFechas desde={f.desde} hasta={f.hasta} onChange={(d, h) => cambiar({ desde: d, hasta: h })} />
              <label className="block"><span className="mb-1 block text-xs font-medium text-ink/60">Pago</span>
                <select value={f.metodo} onChange={(e) => cambiar({ metodo: e.target.value })} className="w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand">
                  <option value="">Todos</option>{Object.entries(METODO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <label className="block"><span className="mb-1 block text-xs font-medium text-ink/60">Entrega</span>
                <select value={f.tipo} onChange={(e) => cambiar({ tipo: e.target.value })} className="w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand">
                  <option value="">Todas</option><option value="MESA">En mesa</option><option value="LLEVAR">Para llevar</option><option value="DOMICILIO">Domicilio</option></select></label>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg bg-sand/50 p-1 text-xs">
                {[["activas", "Vigentes"], ["abiertas", "Abiertas"], ["anuladas", "Anuladas"], ["todas", "Todas"]].map(([k, l]) => (
                  <button key={k} onClick={() => cambiar({ estado: k })} className={`rounded-md px-3 py-1 font-medium ${f.estado === k ? "bg-white shadow-sm" : "text-ink/60"}`}>{l}</button>
                ))}
              </div>
              {hayFiltros && <button onClick={() => { setF(FILTROS_INICIALES); setBuscar(""); setPagina(1); }} className="text-xs font-medium text-brand hover:underline">Limpiar filtros</button>}
            </div>
          </Card>

          {/* Resumen del filtro */}
          {!cargando && !error && (
            <p className="text-sm text-ink/60">
              <b>{datos.count}</b> {datos.count === 1 ? "orden" : "órdenes"}
              {f.estado !== "anuladas" && <> · Total vigente: <b className="text-brand">${Number(datos.total_monto).toFixed(2)}</b></>}
            </p>
          )}

          {error ? (
            <p className="py-8 text-center text-sm text-red-500">{error}</p>
          ) : cargando && datos.results.length === 0 ? (
            <p className="py-8 text-center text-sm text-ink/40">Cargando…</p>
          ) : datos.results.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-10 text-ink/40">
              <Receipt size={28} />
              <p className="text-sm">{hayFiltros ? "No hay órdenes con esos filtros." : "Aún no hay órdenes registradas."}</p>
            </div>
          ) : (
            <div className={`grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 ${cargando ? "opacity-60" : ""}`}>
              {datos.results.map((v) => {
                const e = entregaLabel(v);
                return (
                  <button key={v.id} onClick={() => setSel(v)} className={`rounded-xl border p-4 text-left shadow-sm transition hover:shadow ${v.anulada ? "border-red-200 bg-red-50/40" : "border-sand bg-white hover:border-brand"}`}>
                    <div className="flex items-center justify-between">
                      <span className="text-base font-bold">Orden #{v.numero_orden ?? v.id}</span>
                      <span className={`text-xl font-bold ${v.anulada ? "text-ink/40 line-through" : "text-brand"}`}>${v.monto_total}</span>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink/60">
                      <span className="inline-flex items-center gap-1"><e.icon size={13} /> {e.txt}</span>
                      <span className="inline-flex items-center gap-1"><Clock size={13} /> {hora(v.creado_en)}</span>
                    </div>
                    <div className="mt-1.5 flex items-center justify-between">
                      <span className="inline-flex items-center gap-1 text-xs text-ink/50"><User size={12} /> {v.cliente_nombre}</span>
                      {v.anulada ? <Pill tone="bad">Anulada</Pill>
                        : v.estado === "ABIERTA" ? <Pill tone="warn">Abierta · pendiente ${Number(v.pendiente).toFixed(2)}</Pill>
                        : <Pill tone="neutral">{METODO[v.metodo_pago] || v.metodo_pago}</Pill>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {/* Paginación */}
          <Paginador pagina={pagina} total={totalPaginas} onChange={setPagina} deshabilitado={cargando} />
        </>
      )}

      {vista === "auditoria" && (
        <>
          <p className="text-sm text-ink/60">Registro de las órdenes anuladas: quién, cuándo y por qué. No se puede editar ni borrar.</p>
          {cargando && aud.results.length === 0 ? <p className="py-8 text-center text-sm text-ink/40">Cargando…</p>
            : aud.results.length === 0 ? (
              <div className="flex flex-col items-center gap-2 py-10 text-ink/40"><ShieldAlert size={28} /><p className="text-sm">No se ha anulado ninguna orden.</p></div>
            ) : (
              <div className="space-y-3">
                {aud.results.map((a) => (
                  <Card key={a.id} className="p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-semibold">Orden #{a.detalle?.numero_orden} anulada <span className="font-normal text-ink/50">· ${a.detalle?.monto_total}</span></div>
                      <span className="text-xs text-ink/50">{hora(a.creado_en)}</span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink/70">
                      <span className="inline-flex items-center gap-1"><UserCheck size={14} className="text-brand" /> Anuló: <b>{a.usuario_nombre || "—"}</b></span>
                      {a.detalle?.vendedor && <span>Vendedor original: {a.detalle.vendedor}</span>}
                      <span>{METODO[a.detalle?.metodo_pago] || a.detalle?.metodo_pago}</span>
                    </div>
                    <p className="mt-2 rounded-lg bg-sand/40 px-3 py-2 text-sm"><span className="text-ink/50">Motivo: </span>{a.detalle?.motivo}</p>
                    {a.detalle?.items?.length > 0 && (
                      <p className="mt-2 text-xs text-ink/50">{a.detalle.items.map((i) => `${i.cantidad}× ${i.nombre}`).join(" · ")}</p>
                    )}
                  </Card>
                ))}
              </div>
            )}
          <Paginador pagina={pagAud} total={totalPagAud} onChange={setPagAud} deshabilitado={cargando} />
        </>
      )}

      {/* Detalle */}
      <Modal open={!!sel && !anulando && !cobroAnular} onClose={() => setSel(null)} title={sel ? `Orden #${sel.numero_orden ?? sel.id}` : ""} size="md"
        footer={sel && admin && !sel.anulada ? <Button variant="danger" onClick={() => { setMotivo(""); setErrAnular(""); setAnulando(true); }}><Ban size={15} /> Anular orden</Button> : null}>
        {sel && (
          <div className="space-y-4">
            {sel.anulada && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                <div className="font-semibold">Orden anulada</div>
                <div>Por <b>{sel.anulada_por_nombre || "—"}</b> el {hora(sel.anulada_en)}</div>
                <div className="mt-1">Motivo: {sel.motivo_anulacion}</div>
              </div>
            )}
            <div className="grid grid-cols-2 gap-3 text-sm">
              <div><div className="text-xs text-ink/40">Entrega</div><div className="font-medium">{entregaLabel(sel).txt}</div></div>
              <div><div className="text-xs text-ink/40">Pago</div><div className="font-medium">
                {sel.estado === "ABIERTA" ? "Cuenta abierta" : (METODO[sel.metodo_pago] || sel.metodo_pago)}
              </div></div>
              <div><div className="text-xs text-ink/40">Cliente</div><div className="font-medium">{sel.cliente_nombre}{sel.cliente_cedula ? ` · ${sel.cliente_cedula}` : ""}</div></div>
              <div><div className="text-xs text-ink/40">Fecha</div><div className="font-medium">{hora(sel.creado_en)}</div></div>
              <div><div className="text-xs text-ink/40">Atendió</div><div className="font-medium">{sel.vendedor_nombre || "—"}</div></div>
            </div>

            <div className="rounded-xl border border-sand">
              {sel.detalles?.map((d) => (
                <div key={d.id} className="flex items-center justify-between border-b border-sand/60 px-4 py-2 text-sm last:border-0">
                  <span><b>{d.cantidad}×</b> {d.item_nombre}</span>
                  <span className="text-ink/60">${d.subtotal}</span>
                </div>
              ))}
              {Number(sel.costo_envase) > 0 && (
                <div className="flex items-center justify-between border-t border-sand/60 px-4 py-2 text-sm">
                  <span>Envases</span><span className="text-ink/60">${sel.costo_envase}</span>
                </div>
              )}
            </div>

            {/* Cobros: cada persona que pagó una parte */}
            {sel.cobros?.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-medium text-ink/60">Cobros ({sel.cobros.filter((c) => !c.anulado).length}){sel.estado === "ABIERTA" && !sel.anulada && <span className="ml-2 font-semibold text-amber-600">Pendiente ${Number(sel.pendiente).toFixed(2)}</span>}</div>
                {sel.cobros.map((c) => (
                  <div key={c.id} className={`rounded-xl border px-3 py-2 text-sm ${c.anulado ? "border-red-200 bg-red-50/40" : "border-sand"}`}>
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">Pago {c.numero} {c.anulado && <Pill tone="bad">Anulado</Pill>}</span>
                      <span className={`font-bold ${c.anulado ? "text-ink/40 line-through" : "text-brand"}`}>${Number(c.total).toFixed(2)}</span>
                    </div>
                    <div className="mt-0.5 text-xs text-ink/60">{c.items.map((i) => `${i.cantidad}× ${i.nombre}`).join(" · ")}{Number(c.envase) > 0 ? " · envases" : ""}</div>
                    <div className="mt-0.5 flex flex-wrap items-center justify-between gap-2 text-xs text-ink/50">
                      <span>{c.pagos.map((pg) => `${METODO[pg.metodo] || pg.metodo} $${Number(pg.monto).toFixed(2)}`).join(" + ")} · cobró {c.cobrado_por_nombre || "—"}</span>
                      {admin && !c.anulado && !sel.anulada && (
                        <button onClick={() => { setMotivo(""); setErrAnular(""); setQuitarProd(false); setCobroAnular(c); }} className="font-medium text-red-600 hover:underline">Anular este pago</button>
                      )}
                    </div>
                    {c.anulado && <div className="mt-1 text-xs text-red-600">Anulado por {c.anulado_por_nombre || "—"}: {c.motivo_anulacion}</div>}
                  </div>
                ))}
              </div>
            )}

            <div className="space-y-1 text-sm">
              <div className="flex items-center justify-between text-base font-bold"><span>Total</span><span className={sel.anulada ? "text-ink/40 line-through" : "text-brand"}>${sel.monto_total}</span></div>
              {sel.monto_recibido != null && (
                <>
                  <div className="flex items-center justify-between text-ink/60"><span>Recibido</span><span>${sel.monto_recibido}</span></div>
                  <div className="flex items-center justify-between text-ink/60"><span>Vuelto</span><span>${Number(sel.vuelto).toFixed(2)}</span></div>
                </>
              )}
            </div>
          </div>
        )}
      </Modal>

      {/* Anular un solo cobro */}
      <Modal open={!!cobroAnular} onClose={() => setCobroAnular(null)} size="md" title="Anular un pago de la orden"
        footer={<><Button variant="ghost" onClick={() => setCobroAnular(null)}>Cancelar</Button>
          <Button variant="danger" onClick={anularCobro} disabled={enviando || motivo.trim().length < 3}>Sí, anular este pago</Button></>}>
        {cobroAnular && sel && (
          <div className="space-y-3 text-sm">
            <p>Vas a anular el <b>pago {cobroAnular.numero}</b> de la orden #{sel.numero_orden ?? sel.id} por <b className="text-brand">${Number(cobroAnular.total).toFixed(2)}</b>
              {" "}({cobroAnular.items.map((i) => `${i.cantidad}× ${i.nombre}`).join(", ")}).</p>
            <p className="text-ink/70">La orden <b>no se anula</b>: sigue abierta con lo demás cobrado, y el dinero de este pago deja de contar en los reportes.</p>
            <label className="flex items-start gap-2 rounded-lg border border-sand p-3">
              <input type="checkbox" checked={quitarProd} onChange={(e) => setQuitarProd(e.target.checked)} className="mt-0.5" />
              <span><b>También quitar estos productos de la orden</b><br /><span className="text-ink/60">Úsalo si el cliente no los quería: se descuentan de la cuenta y el stock se repone. Si no lo marcas, quedan pendientes de cobro.</span></span>
            </label>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-ink/60">Motivo (obligatorio)</span>
              <textarea autoFocus rows={3} maxLength={255} value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ej. Se cobró al cliente equivocado"
                className="w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand" />
            </label>
            {errAnular && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-600">{errAnular}</p>}
          </div>
        )}
      </Modal>

      {/* Confirmar anulación */}
      <Modal open={anulando} onClose={() => setAnulando(false)} size="md" title="Anular orden"
        footer={<><Button variant="ghost" onClick={() => setAnulando(false)}>Cancelar</Button>
          <Button variant="danger" onClick={anular} disabled={enviando || motivo.trim().length < 3}>Sí, anular orden</Button></>}>
        {sel && (
          <div className="space-y-3 text-sm">
            <p>Vas a anular la <b>orden #{sel.numero_orden ?? sel.id}</b> por <b className="text-brand">${sel.monto_total}</b>.</p>
            <ul className="list-disc space-y-1 pl-5 text-ink/70">
              <li>La orden <b>no se borra</b>: queda marcada como anulada y no cuenta en las ventas ni en los reportes.</li>
              <li>El stock de insumos que consumió <b>se repone</b>.</li>
              <li>Queda registrado que la anulaste tú, con la fecha y el motivo.</li>
            </ul>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-ink/60">Motivo de la anulación (obligatorio)</span>
              <textarea autoFocus rows={3} maxLength={255} value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ej. Pedido duplicado por error al cobrar"
                className="w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand" />
            </label>
            {errAnular && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-600">{errAnular}</p>}
          </div>
        )}
      </Modal>
    </div>
  );
}
