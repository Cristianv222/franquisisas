import { useEffect, useMemo, useState } from "react";
import {
  ShoppingCart, Plus, Minus, Check, AlertCircle, Banknote, ArrowLeftRight,
  QrCode, CreditCard, User, UserPlus, X, Utensils, ShoppingBag, Search, PackageOpen, Split, Trash2, FolderOpen, LogOut,
} from "lucide-react";
import { api } from "./api";
import { esAdminFranquicia } from "./auth";
import { Card, Button, Select, Modal, Field, Input } from "./ui";
import MesaFigura from "./MesaFigura";

const METODOS = [
  ["EFECTIVO", "Efectivo", Banknote],
  ["TRANSFERENCIA", "Transferencia", ArrowLeftRight],
  ["DEUNA", "De una (QR)", QrCode],
  ["TARJETA", "Tarjeta", CreditCard],
];

export default function Vender({ irA }) {
  const [items, setItems] = useState([]);
  const [cart, setCart] = useState({});
  const [metodo, setMetodo] = useState("EFECTIVO");
  const [recibido, setRecibido] = useState("");
  // Cuenta dividida: varios pagos que deben sumar el total.
  const [dividir, setDividir] = useState(false);
  const [pagos, setPagos] = useState([]);
  const [partes, setPartes] = useState("2");
  // Cuenta abierta (una sola orden por mesa): se carga desde el servidor y se cobra por partes.
  const [cuenta, setCuenta] = useState(null);
  const [sel, setSel] = useState({}); // detalle id -> cantidad a cobrar ahora
  const [abiertas, setAbiertas] = useState([]);
  const [abiertasOpen, setAbiertasOpen] = useState(false);
  const [msg, setMsg] = useState(null);
  const [mesas, setMesas] = useState([]);

  // Entrega
  const [entrega, setEntrega] = useState("MESA"); // MESA | LLEVAR
  const [mesa, setMesa] = useState("");

  // Tarifa de envases (para llevar). undefined = cargando, null = sin configurar.
  const [tarifa, setTarifa] = useState(undefined);
  const [avisoEnvase, setAvisoEnvase] = useState(false);
  const admin = esAdminFranquicia();

  // Cliente
  const [cliente, setCliente] = useState(null); // null = Consumidor Final
  const [busqueda, setBusqueda] = useState("");
  const [resultados, setResultados] = useState([]);
  const [regOpen, setRegOpen] = useState(false);
  const [nuevo, setNuevo] = useState({ cedula: "", nombre: "", telefono: "" });
  const [regMsg, setRegMsg] = useState("");

  // Fecha local del equipo (no UTC): toISOString() daría "mañana" después de las 7 pm en Ecuador.
  const d0 = new Date();
  const hoy = `${d0.getFullYear()}-${String(d0.getMonth() + 1).padStart(2, "0")}-${String(d0.getDate()).padStart(2, "0")}`;

  async function cargar() {
    const i = await api.get("/franquicias/items/disponibles/");
    setItems(i.ok ? await i.json() : []);
    const m = await api.get("/franquicias/mesas/");
    setMesas(m.ok ? (await m.json()).map((x) => ({ ...x, pos_x: Number(x.pos_x), pos_y: Number(x.pos_y) })) : []);
    const fr = await api.get("/franquicias/franquicias/mia/");
    if (fr.ok) { const d = await fr.json(); setTarifa(d.tarifa_envase == null ? null : Number(d.tarifa_envase)); }
    else setTarifa(null);
  }
  useEffect(() => { cargar(); }, []);

  // Búsqueda de clientes con pequeño debounce.
  useEffect(() => {
    if (busqueda.trim().length < 2) { setResultados([]); return; }
    const t = setTimeout(async () => {
      const r = await api.get(`/franquicias/clientes/?q=${encodeURIComponent(busqueda.trim())}`);
      setResultados(r.ok ? await r.json() : []);
    }, 250);
    return () => clearTimeout(t);
  }, [busqueda]);

  const add = (id) => setCart((c) => ({ ...c, [id]: (c[id] || 0) + 1 }));
  const sub = (id) => setCart((c) => { const n = { ...c }; n[id] = (n[id] || 0) - 1; if (n[id] <= 0) delete n[id]; return n; });
  const lineas = Object.entries(cart).map(([id, q]) => ({ item: Number(id), cantidad: q }));
  const precioDe = (id) => Number(items.find((i) => i.id === id)?.precio || 0);
  const detCuenta = cuenta ? cuenta.detalles : [];
  // Lo que se cobra ahora: lo elegido de la cuenta abierta, o todo el carrito.
  const lineasCobro = cuenta
    ? detCuenta.map((d) => ({ detalle: d.id, cantidad: Math.min(sel[d.id] || 0, d.pendiente) })).filter((l) => l.cantidad > 0)
    : lineas;
  const subtotal = cuenta
    ? lineasCobro.reduce((a, l) => a + Number(detCuenta.find((d) => d.id === l.detalle).precio_unitario) * l.cantidad, 0)
    : lineas.reduce((a, l) => a + precioDe(l.item) * l.cantidad, 0);
  // Envase: cargo fijo de para llevar, una sola vez (con el primer cobro de la cuenta).
  const envasePend = cuenta
    ? Math.max(Number(cuenta.costo_envase || 0) - cuenta.cobros.filter((c) => !c.anulado).reduce((a, c) => a + Number(c.envase), 0), 0)
    : 0;
  const envase = cuenta
    ? (lineasCobro.length > 0 ? envasePend : 0)
    : (entrega !== "MESA" && tarifa != null && lineas.length > 0 ? tarifa : 0);
  const total = subtotal + envase;
  const pendienteCuenta = cuenta ? Number(cuenta.pendiente) : 0;
  const cobrarSel = (id, delta, max) => setSel((s) => ({ ...s, [id]: Math.max(0, Math.min(max, (s[id] || 0) + delta)) }));

  async function cargarAbiertas() {
    const r = await api.get("/franquicias/ventas/?cuenta=abierta");
    setAbiertas(r.ok ? await r.json() : []);
  }
  useEffect(() => { cargarAbiertas(); }, []);

  function cargarCuenta(v) {
    setCuenta(v); setSel({}); setRecibido(""); desactivarDividir();
    setEntrega(v.tipo_entrega === "MESA" ? "MESA" : "LLEVAR");
    setMesa(v.mesa || "");
  }
  function salirCuenta() {   // la cuenta sigue abierta en el servidor; solo se deja de mostrar
    setCuenta(null); setSel({}); setCart({}); setMesa(""); setEntrega("MESA"); setCliente(null);
    setRecibido(""); desactivarDividir();
  }

  // Para llevar exige tener la tarifa configurada; si no, se avisa y no se deja seleccionar.
  function elegirEntrega(tipo) {
    if (tipo !== "MESA") {
      if (tarifa === undefined) return;               // aún cargando
      if (tarifa === null) { setAvisoEnvase(true); return; }
    }
    setEntrega(tipo);
  }

  const cent = (x) => Math.round((parseFloat(x) || 0) * 100);
  const asignado = pagos.reduce((a, p) => a + cent(p.monto), 0);
  const faltante = cent(total) - asignado; // en centavos: >0 falta, <0 sobra
  const nuevoPago = (metodo = "EFECTIVO", monto = "") => ({ metodo, monto, recibido: "" });
  function activarDividir() { setDividir(true); setPagos([nuevoPago("EFECTIVO"), nuevoPago("TARJETA")]); }
  function desactivarDividir() { setDividir(false); setPagos([]); }
  const setPago = (i, campo, valor) => setPagos((ps) => ps.map((p, k) => (k === i ? { ...p, [campo]: valor } : p)));
  function completarPago(i) {
    const otros = pagos.reduce((a, p, k) => a + (k === i ? 0 : cent(p.monto)), 0);
    const resto = cent(total) - otros;
    if (resto > 0) setPago(i, "monto", (resto / 100).toFixed(2));
  }
  // Partir en N partes iguales (el último absorbe los centavos).
  function partirIgual() {
    const n = Math.min(Math.max(parseInt(partes) || 2, 2), 12);
    const base = Math.floor(cent(total) / n);
    setPagos(Array.from({ length: n }, (_, k) => nuevoPago("EFECTIVO", ((k === n - 1 ? cent(total) - base * (n - 1) : base) / 100).toFixed(2))));
  }

  const vuelto = useMemo(() => {
    const r = parseFloat(recibido);
    if (metodo !== "EFECTIVO" || isNaN(r)) return null;
    return r - total;
  }, [recibido, total, metodo]);

  function seleccionarCliente(c) {
    setCliente(c);
    setBusqueda("");
    setResultados([]);
  }

  async function registrarCliente(e) {
    e.preventDefault(); setRegMsg("");
    if (!nuevo.nombre.trim()) { setRegMsg("El nombre es obligatorio."); return; }
    const res = await api.post("/franquicias/clientes/", nuevo);
    const d = await res.json();
    if (res.ok) { seleccionarCliente(d); setRegOpen(false); setNuevo({ cedula: "", nombre: "", telefono: "" }); }
    else setRegMsg(d.cedula?.[0] || "No se pudo registrar el cliente.");
  }

  // Valida el pago elegido (único o dividido) contra el total de este cobro.
  function errorDePago() {
    if (dividir) {
      if (pagos.length < 2) return "Para dividir el pago agrega al menos dos pagos.";
      if (pagos.some((p) => cent(p.monto) <= 0)) return "Cada pago debe tener un monto mayor a 0.";
      if (faltante !== 0) return faltante > 0 ? `Faltan $${(faltante / 100).toFixed(2)} por cubrir.` : `Los pagos se pasan por $${(-faltante / 100).toFixed(2)}.`;
      if (pagos.some((p) => p.metodo === "EFECTIVO" && p.recibido !== "" && cent(p.recibido) < cent(p.monto))) return "Un efectivo recibido no cubre su parte.";
    } else if (metodo === "EFECTIVO" && recibido !== "" && vuelto < 0) return "El monto recibido no cubre el total.";
    return null;
  }
  const cuerpoPago = () => (dividir
    ? { pagos: pagos.map((p) => ({ metodo: p.metodo, monto: p.monto, recibido: p.metodo === "EFECTIVO" && p.recibido !== "" ? p.recibido : null })) }
    : { metodo_pago: metodo, monto_recibido: metodo === "EFECTIVO" && recibido !== "" ? recibido : null });

  function textoImpresion(imp, queSale) {
    const ok = imp?.estado === "encolada";
    return { ok, aviso: imp && !ok ? `Se guardó, pero no se imprimió: ${imp.detalle}` : null, txt: ok ? ` Imprimiendo ${queSale}…` : "" };
  }

  // Valida lo común antes de crear una orden (carrito, envase, mesa).
  function errorDeOrden() {
    if (lineas.length === 0) return "Agrega al menos un producto.";
    if (entrega !== "MESA" && tarifa == null) { setAvisoEnvase(true); return "-"; }
    if (entrega === "MESA" && mesas.length > 0 && !mesa) return "Selecciona la mesa en el croquis.";
    return null;
  }
  const cuerpoOrden = () => ({
    fecha_venta: hoy, detalles: lineas, tipo_entrega: entrega,
    mesa: entrega === "MESA" && mesa ? Number(mesa) : null, cliente: cliente ? cliente.id : null,
  });
  function falloDeCreacion(d) {
    if (d.codigo === "tarifa_envase_no_configurada") { setTarifa(null); setEntrega("MESA"); setAvisoEnvase(true); }
    else setMsg({ err: d.detail || JSON.stringify(d) });
  }

  // Pago completo de una vez (como siempre): una orden, un ticket.
  async function vender() {
    setMsg(null);
    const e = errorDeOrden() || errorDePago();
    if (e) { if (e !== "-") setMsg({ err: e }); return; }
    const res = await api.post("/franquicias/ventas/", { ...cuerpoOrden(), ...cuerpoPago() });
    const d = await res.json();
    if (res.ok) {
      const v = d.vuelto != null ? ` · Vuelto: $${Number(d.vuelto).toFixed(2)}` : "";
      const im = textoImpresion(d.impresion, "ticket y comanda");
      setMsg({ ok: `Orden #${d.numero_orden} registrada por $${d.monto_total}${v}.${im.txt}`, aviso: im.aviso });
      setCart({}); setRecibido(""); setMesa(""); setCliente(null); desactivarDividir();
      cargar();
    } else falloDeCreacion(d);
  }

  // Guarda el carrito como cuenta abierta (va a cocina) para cobrarla por partes.
  async function abrirCuenta() {
    setMsg(null);
    const e = errorDeOrden();
    if (e) { if (e !== "-") setMsg({ err: e }); return; }
    const res = await api.post("/franquicias/ventas/", { ...cuerpoOrden(), abierta: true });
    const d = await res.json();
    if (res.ok) {
      const im = textoImpresion(d.impresion, "pedido a cocina");
      cargarCuenta(d); setCart({}); setCliente(null);
      setMsg({ ok: `Cuenta #${d.numero_orden} abierta. Elige qué se cobra ahora.${im.txt}`, aviso: im.aviso });
      cargar(); cargarAbiertas();
    } else falloDeCreacion(d);
  }

  // Cobra una parte de la cuenta abierta; el resto queda en la misma orden.
  async function cobrarCuenta() {
    setMsg(null);
    if (lineasCobro.length === 0) { setMsg({ err: "Elige qué productos se cobran ahora." }); return; }
    const e = errorDePago();
    if (e) { setMsg({ err: e }); return; }
    const res = await api.post(`/franquicias/ventas/${cuenta.id}/pagar/`, { fecha: hoy, items: lineasCobro, ...cuerpoPago() });
    const d = await res.json();
    if (!res.ok) { setMsg({ err: d.detail || JSON.stringify(d) }); return; }
    const vuelto = d.cobro?.vuelto != null ? ` · Vuelto: $${Number(d.cobro.vuelto).toFixed(2)}` : "";
    const im = textoImpresion(d.impresion, "ticket");
    const cerrada = d.estado === "PAGADA";
    setMsg({
      ok: `Orden #${d.numero_orden} · pago ${d.cobro.numero} por $${Number(d.cobro.total).toFixed(2)}${vuelto}. ${cerrada ? "Orden pagada por completo." : `Quedan por cobrar $${Number(d.pendiente).toFixed(2)}.`}${im.txt}`,
      aviso: im.aviso,
    });
    if (cerrada) salirCuenta(); else { setCuenta(d); setSel({}); setRecibido(""); desactivarDividir(); }
    cargarAbiertas();
  }

  // Tocar un producto: suma al carrito, o se agrega a la cuenta abierta (va a cocina).
  async function agregarProducto(id) {
    if (!cuenta) { add(id); return; }
    setMsg(null);
    const res = await api.post(`/franquicias/ventas/${cuenta.id}/agregar/`, { detalles: [{ item: id, cantidad: 1 }] });
    const d = await res.json();
    if (res.ok) { setCuenta(d); cargarAbiertas(); }
    else setMsg({ err: d.detail || JSON.stringify(d) });
  }

  return (
    <div className="grid grid-cols-1 gap-6 lg:h-full lg:grid-cols-3 lg:grid-rows-[minmax(0,1fr)]">
      {/* Productos: es lo unico que se desplaza */}
      <div className="lg:col-span-2 lg:min-h-0 lg:overflow-y-auto lg:pr-2">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {items.map((it) => (
            <button
              key={it.id}
              disabled={!it.disponible}
              onClick={() => agregarProducto(it.id)}
              className={`relative overflow-hidden rounded-xl border bg-white text-left shadow-sm transition ${
                it.disponible ? "border-sand hover:border-brand hover:shadow" : "border-sand opacity-50"
              }`}
            >
              {it.imagen ? <img src={it.imagen} alt="" className="h-28 w-full object-cover" /> : <div className="h-28 w-full bg-sand" />}
              {!cuenta && cart[it.id] && <span className="absolute right-2 top-2 flex h-6 min-w-6 items-center justify-center rounded-full bg-brand px-1.5 text-xs font-bold text-white">{cart[it.id]}</span>}
              <div className="p-3">
                <div className="truncate font-medium">{it.nombre}</div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-brand">${it.precio}</span>
                  {!it.disponible && (
                    <span className="flex items-center gap-1 text-xs font-medium text-red-500">
                      <AlertCircle size={13} /> {it.sin_receta ? "Sin receta" : "Sin stock"}
                    </span>
                  )}
                </div>
                {!it.disponible && it.faltantes?.length > 0 && (
                  <div className="mt-1.5 rounded-md bg-red-50 px-2 py-1 text-[11px] leading-tight text-red-600">
                    Falta: {it.faltantes.join(", ")}
                  </div>
                )}
              </div>
            </button>
          ))}
          {items.length === 0 && <p className="col-span-full text-sm text-ink/40">No hay productos asignados a tu franquicia todavía.</p>}
        </div>
      </div>

      {/* Orden */}
      <Card className="flex h-fit flex-col p-0 lg:h-full lg:min-h-0 lg:overflow-hidden">
       <div className="p-5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 font-semibold"><ShoppingCart size={18} className="text-brand" /> {cuenta ? `Cuenta #${cuenta.numero_orden}` : "Orden"}</h3>
          <button onClick={() => { cargarAbiertas(); setAbiertasOpen(true); }} className="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-ink/60 ring-1 ring-sand hover:ring-brand">
            <FolderOpen size={13} /> Cuentas abiertas{abiertas.length > 0 && <span className="rounded-full bg-brand px-1.5 text-[10px] font-bold text-white">{abiertas.length}</span>}
          </button>
        </div>

        {/* Cuenta abierta: la mesa/entrega ya están definidas */}
        {cuenta && (
          <div className="mb-3 flex items-center justify-between rounded-lg border border-brand/30 bg-brand/5 px-3 py-2 text-sm">
            <div>
              <div className="font-medium text-brand">{cuenta.tipo_entrega === "MESA" ? `Mesa ${cuenta.mesa ?? "—"}` : "Para llevar"}</div>
              <div className="text-xs text-ink/50">{cuenta.cliente_nombre} · total ${Number(cuenta.monto_total).toFixed(2)} · pendiente ${pendienteCuenta.toFixed(2)}</div>
            </div>
            <button onClick={salirCuenta} className="flex items-center gap-1 text-xs text-ink/60 hover:text-brand" title="La cuenta sigue abierta; podrás retomarla en «Cuentas abiertas»"><LogOut size={14} /> Salir</button>
          </div>
        )}

        {/* Entrega */}
        {!cuenta && <div className="mb-3">
          <div className="mb-1 flex gap-2">
            {[["MESA", "Mesa", Utensils], ["LLEVAR", "Para llevar", ShoppingBag]].map(([k, l, Icon]) => (
              <button key={k} onClick={() => elegirEntrega(k)} className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-2 py-1.5 text-sm ${entrega === k ? "border-brand bg-brand/10 text-brand" : "border-sand text-ink/60"}`}><Icon size={14} /> {l}</button>
            ))}
          </div>
          {entrega === "MESA" && (
            mesas.length > 0 ? (
              <>
                <div className="relative aspect-[16/10] w-full overflow-hidden rounded-xl border border-sand bg-[linear-gradient(to_right,#00000008_1px,transparent_1px),linear-gradient(to_bottom,#00000008_1px,transparent_1px)] bg-[size:24px_24px]">
                  {mesas.map((m) => (
                    <MesaFigura
                      key={m.id}
                      mesa={m}
                      interactive
                      selected={Number(mesa) === m.numero}
                      onClick={() => setMesa(m.numero)}
                    />
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-ink/40">{mesa ? `Mesa ${mesa} seleccionada.` : "Toca una mesa en el croquis."}</p>
              </>
            ) : (
              <p className="text-xs text-ink/40">No has configurado mesas (ve a Configuración).</p>
            )
          )}
        </div>}

        {/* Cliente */}
        {!cuenta && <div className="mb-3">
          {cliente ? (
            <div className="flex items-center justify-between rounded-lg border border-sand bg-sand/30 px-3 py-2">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-sm font-medium"><User size={14} className="text-brand" /> {cliente.nombre}</div>
                {cliente.cedula && <div className="text-xs text-ink/50">CI: {cliente.cedula}</div>}
              </div>
              <button onClick={() => setCliente(null)} className="text-ink/40 hover:text-red-500" title="Quitar"><X size={16} /></button>
            </div>
          ) : (
            <div className="relative">
              <div className="flex gap-2">
                <div className="relative flex-1">
                  <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink/40" />
                  <input
                    value={busqueda}
                    onChange={(e) => setBusqueda(e.target.value)}
                    placeholder="Cliente: cédula o nombre…"
                    className="w-full rounded-lg border border-sand bg-white py-2 pl-8 pr-3 text-sm outline-none focus:border-brand"
                  />
                </div>
                <Button variant="outline" className="shrink-0 px-2.5" onClick={() => { setRegOpen(true); setRegMsg(""); }} title="Registrar cliente"><UserPlus size={16} /></Button>
              </div>
              {resultados.length > 0 && (
                <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-sand bg-white shadow-lg">
                  {resultados.map((c) => (
                    <button key={c.id} onClick={() => seleccionarCliente(c)} className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-sand/40">
                      <span className="font-medium">{c.nombre}</span>
                      {c.cedula && <span className="text-xs text-ink/50">{c.cedula}</span>}
                    </button>
                  ))}
                </div>
              )}
              <p className="mt-1 text-[11px] text-ink/40">Sin cliente = Consumidor Final.</p>
            </div>
          )}
        </div>}

        {/* Líneas */}
        {cuenta ? (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-ink/60">Elige qué se cobra ahora</span>
              {cuenta.pendiente > 0 && <button onClick={() => setSel(Object.fromEntries(detCuenta.filter((d) => d.pendiente > 0).map((d) => [d.id, d.pendiente])))} className="text-xs text-brand hover:underline">Todo lo pendiente</button>}
            </div>
            {detCuenta.map((d) => {
              const k = Math.min(sel[d.id] || 0, d.pendiente);
              const pagado = d.pagado >= d.cantidad;
              return (
                <div key={d.id} className={`rounded-lg px-3 py-2 text-sm ring-1 ${pagado ? "bg-green-50/60 ring-green-200" : k > 0 ? "bg-brand/5 ring-brand/40" : "ring-sand"}`}>
                  <div className="flex items-center justify-between">
                    <span className="mr-2 truncate">{d.item_nombre}</span>
                    <span className="shrink-0 text-xs text-ink/50">{d.cantidad} × ${Number(d.precio_unitario).toFixed(2)}</span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between">
                    <span className={`text-xs ${pagado ? "font-medium text-green-700" : "text-ink/60"}`}>
                      {pagado ? "Pagado" : d.pagado > 0 ? `${d.pagado} pagado · ${d.pendiente} pendiente` : "Cobrar ahora"}
                    </span>
                    {!pagado && (
                      <div className="flex items-center gap-2">
                        <button onClick={() => cobrarSel(d.id, -1, d.pendiente)} className="rounded bg-sand p-1 hover:bg-sand/70"><Minus size={14} /></button>
                        <span className="w-5 text-center font-semibold">{k}</span>
                        <button onClick={() => cobrarSel(d.id, 1, d.pendiente)} className="rounded bg-sand p-1 hover:bg-sand/70"><Plus size={14} /></button>
                        <button onClick={() => setSel((x) => ({ ...x, [d.id]: k === d.pendiente ? 0 : d.pendiente }))} className="text-xs text-brand hover:underline">{k === d.pendiente ? "Ninguno" : "Todo"}</button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            <p className="text-[11px] text-ink/40">Toca un producto de la izquierda para agregarlo a esta cuenta.</p>
          </div>
        ) : (
          <div className="space-y-2">
            {lineas.map((l) => {
              const it = items.find((i) => i.id === l.item);
              return (
                <div key={l.item} className="flex items-center justify-between text-sm">
                  <span className="mr-2 truncate">{it?.nombre}</span>
                  <div className="flex items-center gap-2">
                    <button onClick={() => sub(l.item)} className="rounded bg-sand p-1 hover:bg-sand/70"><Minus size={14} /></button>
                    <span className="w-5 text-center">{l.cantidad}</span>
                    <button onClick={() => add(l.item)} className="rounded bg-sand p-1 hover:bg-sand/70"><Plus size={14} /></button>
                  </div>
                </div>
              );
            })}
            {lineas.length === 0 && <p className="text-sm text-ink/40">Toca un producto para agregarlo.</p>}
          </div>
        )}

        <div className="my-4 border-t border-sand" />

        {/* Método de pago */}
        <div className="mb-1 flex items-center justify-between">
          <label className="block text-xs font-medium text-ink/60">Método de pago</label>
          <button onClick={dividir ? desactivarDividir : activarDividir} className={`flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ${dividir ? "bg-brand/10 text-brand" : "text-ink/60 ring-1 ring-sand hover:ring-brand"}`}>
            <Split size={13} /> {dividir ? "Pago único" : "Dividir cuenta"}
          </button>
        </div>

        {!dividir && (
          <div className="mb-3 grid grid-cols-2 gap-2">
            {METODOS.map(([k, label, Icon]) => (
              <button key={k} onClick={() => setMetodo(k)} className={`flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-sm ${metodo === k ? "border-brand bg-brand/10 text-brand" : "border-sand text-ink/60 hover:border-brand/40"}`}>
                <Icon size={15} /> {label}
              </button>
            ))}
          </div>
        )}

        {/* Cuenta dividida */}
        {dividir && (
          <div className="mb-3 space-y-2 rounded-lg border border-sand bg-sand/20 p-3">
            <div className="flex items-center gap-2 text-xs text-ink/60">
              <span>Partir en</span>
              <input type="number" min="2" max="12" value={partes} onChange={(e) => setPartes(e.target.value)} className="w-14 rounded-md border border-sand bg-white px-2 py-1 text-sm outline-none focus:border-brand" />
              <span>partes iguales</span>
              <button onClick={partirIgual} disabled={total <= 0} className="rounded-md bg-white px-2 py-1 font-medium text-brand ring-1 ring-sand hover:ring-brand disabled:opacity-40">Aplicar</button>
            </div>
            {pagos.map((p, i) => (
              <div key={i} className="rounded-lg bg-white p-2 ring-1 ring-sand">
                <div className="flex items-center gap-2">
                  <span className="w-5 text-center text-xs font-semibold text-ink/40">{i + 1}</span>
                  <select value={p.metodo} onChange={(e) => setPago(i, "metodo", e.target.value)} className="min-w-0 flex-1 rounded-md border border-sand bg-white px-2 py-1.5 text-sm outline-none focus:border-brand">
                    {METODOS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                  </select>
                  <div className="relative w-24">
                    <span className="absolute left-2 top-1/2 -translate-y-1/2 text-sm text-ink/40">$</span>
                    <input type="number" step="0.01" min="0" value={p.monto} onChange={(e) => setPago(i, "monto", e.target.value)} placeholder="0.00" className="w-full rounded-md border border-sand bg-white py-1.5 pl-5 pr-2 text-sm outline-none focus:border-brand" />
                  </div>
                  {pagos.length > 2 && <button onClick={() => setPagos((ps) => ps.filter((_, k) => k !== i))} className="text-ink/40 hover:text-red-500" title="Quitar pago"><Trash2 size={15} /></button>}
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-2 pl-7 text-xs">
                  {p.metodo === "EFECTIVO" ? (
                    <span className="flex items-center gap-1.5 text-ink/50">
                      Recibe $
                      <input type="number" step="0.01" min="0" value={p.recibido} onChange={(e) => setPago(i, "recibido", e.target.value)} placeholder="opcional" className="w-20 rounded-md border border-sand bg-white px-2 py-1 text-xs outline-none focus:border-brand" />
                      {p.recibido !== "" && cent(p.recibido) >= cent(p.monto) && cent(p.monto) > 0 && <b className="text-green-600">vuelto ${((cent(p.recibido) - cent(p.monto)) / 100).toFixed(2)}</b>}
                    </span>
                  ) : <span />}
                  <button onClick={() => completarPago(i)} className="text-brand hover:underline">Completar con lo que falta</button>
                </div>
              </div>
            ))}
            <button onClick={() => setPagos((ps) => [...ps, nuevoPago("EFECTIVO")])} className="flex items-center gap-1 text-xs font-medium text-brand hover:underline"><Plus size={13} /> Agregar pago</button>
            <div className={`flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium ${faltante === 0 ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-700"}`}>
              <span>{faltante === 0 ? "Cuenta cubierta" : faltante > 0 ? "Falta por cubrir" : "Se pasa por"}</span>
              <span className="text-base font-bold">{faltante === 0 ? <Check size={16} /> : `$${(Math.abs(faltante) / 100).toFixed(2)}`}</span>
            </div>
          </div>
        )}

        {/* Calculadora de vuelto */}
        {!dividir && metodo === "EFECTIVO" && (
          <div className="mb-3 rounded-lg border border-sand bg-sand/20 p-3">
            <label className="mb-1 block text-xs font-medium text-ink/60">Monto recibido</label>
            <Input type="number" step="0.01" min="0" value={recibido} onChange={(e) => setRecibido(e.target.value)} placeholder="Ej. 20.00" />
            {vuelto != null && (
              <div className={`mt-2 flex items-center justify-between text-sm ${vuelto < 0 ? "text-red-500" : "text-green-600"}`}>
                <span>Vuelto</span>
                <span className="text-lg font-bold">{vuelto < 0 ? "Falta $" + Math.abs(vuelto).toFixed(2) : "$" + vuelto.toFixed(2)}</span>
              </div>
            )}
            <div className="mt-2 flex flex-wrap gap-1.5">
              {[5, 10, 20, 50].map((b) => (
                <button key={b} onClick={() => setRecibido(String(b))} className="rounded-md bg-white px-2 py-1 text-xs text-ink/70 ring-1 ring-sand hover:ring-brand">${b}</button>
              ))}
              <button onClick={() => setRecibido(total.toFixed(2))} className="rounded-md bg-white px-2 py-1 text-xs text-ink/70 ring-1 ring-sand hover:ring-brand">Exacto</button>
            </div>
          </div>
        )}

       </div>

       {/* Pie fijo: el total y el boton de cobrar siempre a la vista */}
       <div className="shrink-0 border-t border-sand bg-white p-5">
        {envase > 0 && (
          <div className="mb-1 flex items-center justify-between text-sm text-ink/60">
            <span>Envases (para llevar)</span><span>${envase.toFixed(2)}</span>
          </div>
        )}
        <div className="mb-3 flex items-center justify-between">
          <span className="text-ink/60">{cuenta ? "Cobrar ahora" : "Total"}</span>
          <span className="text-2xl font-bold">${total.toFixed(2)}</span>
        </div>
        {cuenta && pendienteCuenta - total > 0.004 && (
          <div className="-mt-2 mb-3 flex items-center justify-between text-xs text-ink/50">
            <span>Quedará pendiente en la cuenta</span><span>${(pendienteCuenta - total).toFixed(2)}</span>
          </div>
        )}
        {cuenta ? (
          <Button onClick={cobrarCuenta} className="w-full"><Check size={16} /> Cobrar selección</Button>
        ) : (
          <div className="space-y-2">
            <Button onClick={vender} className="w-full"><Check size={16} /> Registrar venta</Button>
            <Button variant="outline" onClick={abrirCuenta} className="w-full" title="Envía el pedido a cocina y deja la cuenta abierta para cobrarla por partes">Cobrar por productos</Button>
          </div>
        )}
        {msg?.ok && <p className="mt-3 text-sm text-green-600">{msg.ok}</p>}
        {msg?.aviso && <p className="mt-1 text-sm text-amber-600">{msg.aviso}</p>}
        {msg?.err && <p className="mt-3 text-sm text-red-500">{msg.err}</p>}
       </div>
      </Card>

      {/* Cuentas abiertas */}
      <Modal open={abiertasOpen} onClose={() => setAbiertasOpen(false)} title="Cuentas abiertas" size="md"
        footer={<Button variant="ghost" onClick={() => setAbiertasOpen(false)}>Cerrar</Button>}>
        {abiertas.length === 0 ? (
          <p className="text-sm text-ink/50">No hay cuentas abiertas. Usa «Cobrar por productos» para dejar una mesa abierta.</p>
        ) : (
          <div className="space-y-2">
            {abiertas.map((a) => (
              <button key={a.id} onClick={() => { cargarCuenta(a); setCart({}); setAbiertasOpen(false); setMsg(null); }} className="flex w-full items-center justify-between rounded-lg border border-sand px-3 py-2 text-left text-sm hover:border-brand">
                <div>
                  <div className="font-medium">Orden #{a.numero_orden} · {a.tipo_entrega === "MESA" ? `Mesa ${a.mesa ?? "—"}` : "Para llevar"}</div>
                  <div className="text-xs text-ink/50">{a.cliente_nombre} · atendió {a.vendedor_nombre || "—"}</div>
                </div>
                <div className="text-right">
                  <div className="font-semibold text-brand">${Number(a.pendiente).toFixed(2)}</div>
                  <div className="text-[11px] text-ink/40">pendiente de ${Number(a.monto_total).toFixed(2)}</div>
                </div>
              </button>
            ))}
          </div>
        )}
      </Modal>

      {/* Aviso: falta configurar la tarifa de envases */}
      <Modal
        open={avisoEnvase}
        onClose={() => setAvisoEnvase(false)}
        title="Falta configurar la tarifa de envases"
        size="md"
        footer={
          <>
            <Button variant="ghost" onClick={() => setAvisoEnvase(false)}>{admin ? "Ahora no" : "Entendido"}</Button>
            {admin && <Button onClick={() => { setAvisoEnvase(false); irA?.("config", "envase"); }}><PackageOpen size={16} /> Configurar</Button>}
          </>
        }
      >
        <div className="space-y-3 text-sm">
          <p>Para vender <b>para llevar</b> primero hay que definir cuánto se cobra por los envases.</p>
          {admin
            ? <p className="text-ink/60">Pulsa <b>Configurar</b> y te llevamos directo a <b>Configuración › Tarifa de envases</b>.</p>
            : <p className="rounded-lg bg-amber-50 px-3 py-2 text-amber-700">Pídele al administrador de la franquicia que la configure en <b>Configuración › Tarifa de envases</b>.</p>}
        </div>
      </Modal>

      {/* Modal registrar cliente */}
      <Modal
        open={regOpen}
        onClose={() => setRegOpen(false)}
        title="Registrar cliente"
        size="md"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRegOpen(false)}>Cancelar</Button>
            <Button onClick={registrarCliente}><UserPlus size={16} /> Guardar</Button>
          </>
        }
      >
        <form onSubmit={registrarCliente} className="space-y-3">
          <Field label="Nombre"><Input value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} required autoFocus /></Field>
          <Field label="Cédula"><Input value={nuevo.cedula} onChange={(e) => setNuevo({ ...nuevo, cedula: e.target.value })} placeholder="Opcional" /></Field>
          <Field label="Teléfono"><Input value={nuevo.telefono} onChange={(e) => setNuevo({ ...nuevo, telefono: e.target.value })} placeholder="Opcional" /></Field>
          {regMsg && <p className="text-sm text-red-500">{regMsg}</p>}
        </form>
      </Modal>
    </div>
  );
}
