import { useEffect, useState } from "react";
import {
  Receipt, DollarSign, TrendingUp, ShoppingBasket, FileDown, RefreshCw, Trophy, Users, Clock, Ban, Boxes, PackageOpen,
} from "lucide-react";
import { api } from "./api";
import { Card, Table, Button, RangoFechas } from "./ui";

// ---------- Fechas (siempre locales, nunca UTC) ----------
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dias = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d; };
const PERIODOS = [
  ["hoy", "Hoy", () => [ymd(new Date()), ymd(new Date())]],
  ["ayer", "Ayer", () => [ymd(dias(-1)), ymd(dias(-1))]],
  ["semana", "Esta semana", () => { const d = new Date(); const lunes = dias(-((d.getDay() + 6) % 7)); return [ymd(lunes), ymd(d)]; }],
  ["7dias", "Últimos 7 días", () => [ymd(dias(-6)), ymd(new Date())]],
  ["mes", "Este mes", () => { const d = new Date(); return [ymd(new Date(d.getFullYear(), d.getMonth(), 1)), ymd(d)]; }],
  ["mespasado", "Mes pasado", () => { const d = new Date(); return [ymd(new Date(d.getFullYear(), d.getMonth() - 1, 1)), ymd(new Date(d.getFullYear(), d.getMonth(), 0))]; }],
];
const fmtFecha = (iso) => { const [y, m, d] = iso.split("-"); return `${d}/${m}/${y}`; };
const fmtDia = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-EC", { weekday: "short", day: "2-digit", month: "2-digit" });
const $ = (v) => `$${Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

function Kpi({ icon: Icon, label, value, hint }) {
  return (
    <Card className="flex items-center gap-4 p-5">
      <div className="rounded-xl bg-brand-soft/40 p-3 text-brand"><Icon size={22} /></div>
      <div className="min-w-0">
        <div className="truncate text-2xl font-bold">{value}</div>
        <div className="text-sm text-ink/60">{label}</div>
        {hint && <div className="text-xs text-ink/40">{hint}</div>}
      </div>
    </Card>
  );
}

function Seccion({ icon: Icon, titulo, children, className = "" }) {
  return (
    <Card className={`p-6 ${className}`}>
      <h3 className="mb-4 flex items-center gap-2 text-base font-semibold">{Icon && <Icon size={18} className="text-brand" />} {titulo}</h3>
      {children}
    </Card>
  );
}

// Barras horizontales simples (sin librerías): cada fila con su proporción respecto al máximo.
function Barras({ filas, vacio = "Sin datos en este período." }) {
  const max = Math.max(...filas.map((f) => f.valor), 0);
  if (!filas.length) return <p className="py-4 text-center text-sm text-ink/40">{vacio}</p>;
  return (
    <div className="space-y-2">
      {filas.map((f, i) => (
        <div key={i}>
          <div className="mb-0.5 flex items-center justify-between gap-3 text-sm">
            <span className="truncate">{f.etiqueta}</span>
            <span className="shrink-0 text-ink/60">{f.detalle}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-sand/60">
            <div className="h-full rounded-full bg-brand" style={{ width: `${max ? Math.max(3, (f.valor / max) * 100) : 0}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

// Columnas verticales (ventas por día / por hora).
function Columnas({ filas }) {
  const max = Math.max(...filas.map((f) => f.valor), 0);
  return (
    <div className="flex h-40 items-end gap-1.5 overflow-x-auto pb-1">
      {filas.map((f, i) => (
        <div key={i} className="group flex h-full min-w-[26px] flex-1 flex-col items-center justify-end" title={f.titulo}>
          <span className="mb-0.5 text-[10px] font-medium text-ink/60 opacity-0 group-hover:opacity-100">{f.valorTxt}</span>
          <div className="w-full max-w-[34px] rounded-t bg-brand/80 transition group-hover:bg-brand" style={{ height: `${max ? Math.max(3, (f.valor / max) * 100) : 0}%` }} />
          <span className="mt-1 whitespace-nowrap text-[10px] text-ink/50">{f.etiqueta}</span>
        </div>
      ))}
    </div>
  );
}

export default function Reportes() {
  const [periodo, setPeriodo] = useState("hoy");
  const [[desde, hasta], setRango] = useState(PERIODOS[0][2]());
  const [datos, setDatos] = useState(null);
  const [stock, setStock] = useState([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState("");
  const [bajando, setBajando] = useState(false);

  async function cargar() {
    setCargando(true); setError("");
    const r = await api.get(`/franquicias/reportes/resumen/?desde=${desde}&hasta=${hasta}`);
    if (r.ok) setDatos(await r.json());
    else { const d = await r.json().catch(() => ({})); setError(d.detail || "No se pudo cargar el reporte."); }
    setCargando(false);
  }
  useEffect(() => { if (desde && hasta) cargar(); }, [desde, hasta]);
  useEffect(() => { (async () => { const s = await api.get("/franquicias/reportes/stock/"); if (s.ok) setStock(await s.json()); })(); }, []);

  function elegir(clave, calc) { setPeriodo(clave); setRango(calc()); }

  async function descargarPDF() {
    setBajando(true);
    try {
      const r = await api.get(`/franquicias/reportes/resumen/pdf/?desde=${desde}&hasta=${hasta}`);
      if (!r.ok) { setError("No se pudo generar el PDF."); return; }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = desde === hasta ? `reporte-ventas-${desde}.pdf` : `reporte-ventas-${desde}_${hasta}.pdf`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } finally { setBajando(false); }
  }

  const t = datos?.totales;
  const unDia = desde === hasta;
  const sinVentas = datos && t.ordenes === 0;

  return (
    <div className="space-y-6">
      {/* Período + acciones */}
      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-2">
          {PERIODOS.map(([k, l, calc]) => (
            <button key={k} onClick={() => elegir(k, calc)} className={`rounded-full border px-3 py-1.5 text-xs font-medium ${periodo === k ? "border-brand bg-brand/10 text-brand" : "border-sand text-ink/60 hover:border-brand/40"}`}>{l}</button>
          ))}
          <div className="ml-auto flex items-center gap-2">
            <button onClick={cargar} className="flex items-center gap-1.5 rounded-lg bg-sand/60 px-3 py-1.5 text-sm hover:bg-sand"><RefreshCw size={14} /> Actualizar</button>
            <Button onClick={descargarPDF} disabled={bajando || cargando || !datos}><FileDown size={16} /> {bajando ? "Generando…" : "Exportar PDF"}</Button>
          </div>
        </div>
        {/* Rango propio: siempre visible, en cualquier orden, se aplica solo */}
        <div className="mt-3 grid max-w-md grid-cols-2 gap-3">
          <RangoFechas desde={desde} hasta={hasta} obligatorio onChange={(d, h) => { setPeriodo("rango"); setRango([d, h]); }} />
        </div>
        <p className="mt-3 text-sm text-ink/60">Mostrando: <b>{unDia ? fmtFecha(desde) : `${fmtFecha(desde)} al ${fmtFecha(hasta)}`}</b>. Las órdenes anuladas no se cuentan.</p>
      </Card>

      {error && <p className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-600">{error}</p>}

      {datos && (
        <div className={cargando ? "space-y-6 opacity-60" : "space-y-6"}>
          {/* Indicadores */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Kpi icon={DollarSign} label="Ingresos" value={$(t.ingresos)} hint={t.envases > 0 ? `Incluye ${$(t.envases)} de envases` : null} />
            <Kpi icon={Receipt} label="Órdenes" value={t.ordenes} />
            <Kpi icon={TrendingUp} label="Ticket promedio" value={$(t.ticket_promedio)} />
            <Kpi icon={ShoppingBasket} label="Productos vendidos" value={t.productos_vendidos} />
            {datos.por_cobrar?.cantidad > 0 && (
              <Kpi icon={Receipt} label="Por cobrar" value={$(datos.por_cobrar.monto)} hint={`${datos.por_cobrar.cantidad} cuenta(s) abierta(s): aún no cuentan en las ventas`} />
            )}
          </div>

          {sinVentas && <Card className="p-8 text-center text-sm text-ink/50">No hay ventas en este período.</Card>}

          {!sinVentas && (
            <>
              {/* Evolución */}
              {!unDia ? (
                <Seccion icon={TrendingUp} titulo="Ventas por día">
                  <Columnas filas={datos.por_dia.map((d) => ({ etiqueta: fmtDia(d.fecha).replace(".", ""), valor: d.monto, valorTxt: $(d.monto), titulo: `${fmtFecha(d.fecha)} · ${d.cantidad} órdenes · ${$(d.monto)}` }))} />
                </Seccion>
              ) : null}
              <Seccion icon={Clock} titulo="Horas con más ventas">
                <Columnas filas={datos.por_hora.map((h) => ({ etiqueta: `${String(h.hora).padStart(2, "0")}h`, valor: h.monto, valorTxt: $(h.monto), titulo: `${String(h.hora).padStart(2, "0")}:00 · ${h.cantidad} órdenes · ${$(h.monto)}` }))} />
              </Seccion>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <Seccion icon={Trophy} titulo="Productos más vendidos">
                  <Barras filas={datos.mas_vendidos.slice(0, 10).map((p, i) => ({ etiqueta: `${i + 1}. ${p.nombre}`, valor: p.cantidad, detalle: `${p.cantidad} · ${$(p.monto)}` }))} />
                  {datos.mas_vendidos.length > 10 && <p className="mt-3 text-xs text-ink/40">Se muestran los 10 primeros; el PDF incluye hasta 25.</p>}
                </Seccion>

                <Seccion icon={Users} titulo="Ventas por vendedor">
                  <Table head={["Vendedor", "Órdenes", "Monto", "Ticket prom."]}>
                    {datos.por_vendedor.map((v) => (
                      <tr key={v.nombre} className="border-b border-sand/60">
                        <td className="px-3 py-2 font-medium">{v.nombre}</td>
                        <td className="px-3 py-2">{v.cantidad}</td>
                        <td className="px-3 py-2">{$(v.monto)}</td>
                        <td className="px-3 py-2 text-ink/60">{$(v.ticket_promedio)}</td>
                      </tr>
                    ))}
                  </Table>
                  {datos.por_vendedor.some((v) => v.nombre === "Sin registrar") && (
                    <p className="mt-3 text-xs text-ink/40">«Sin registrar»: ventas hechas antes de que el sistema guardara quién vendía.</p>
                  )}
                </Seccion>
              </div>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <Seccion titulo="Ventas por método de pago">
                  <Barras filas={datos.por_metodo_pago.map((m) => ({ etiqueta: m.nombre, valor: m.monto, detalle: `${m.cantidad} · ${$(m.monto)}` }))} />
                </Seccion>
                <Seccion titulo="Ventas por tipo de entrega">
                  <Barras filas={datos.por_tipo_entrega.map((m) => ({ etiqueta: m.nombre, valor: m.monto, detalle: `${m.cantidad} · ${$(m.monto)}` }))} />
                </Seccion>
              </div>

              <Seccion icon={Boxes} titulo="Consumo de insumos en el período">
                <Table head={["Insumo", "Consumo"]}>
                  {datos.consumo.map((c) => (
                    <tr key={c.nombre} className="border-b border-sand/60">
                      <td className="px-3 py-2">{c.nombre}</td>
                      <td className="px-3 py-2"><b>{c.cantidad}</b> <span className="text-ink/50">{c.unidad}</span></td>
                    </tr>
                  ))}
                  {datos.consumo.length === 0 && <tr><td colSpan="2" className="px-3 py-6 text-center text-sm text-ink/40">Sin consumo registrado.</td></tr>}
                </Table>
              </Seccion>
            </>
          )}

          {/* Anuladas: se muestran siempre que existan, aunque no haya ventas */}
          {datos.anuladas.cantidad > 0 && (
            <Seccion icon={Ban} titulo={`Órdenes anuladas (${datos.anuladas.cantidad} · ${$(datos.anuladas.monto)})`}>
              <Table head={["Orden", "Monto", "Anulada por", "Fecha", "Motivo"]}>
                {datos.anuladas.detalle.map((a) => (
                  <tr key={a.numero_orden} className="border-b border-sand/60">
                    <td className="px-3 py-2 font-medium">#{a.numero_orden}</td>
                    <td className="px-3 py-2">{$(a.monto)}</td>
                    <td className="px-3 py-2">{a.por}</td>
                    <td className="px-3 py-2 text-ink/60">{a.en}</td>
                    <td className="px-3 py-2 text-ink/70">{a.motivo}</td>
                  </tr>
                ))}
              </Table>
            </Seccion>
          )}
        </div>
      )}

      {!datos && cargando && <p className="py-10 text-center text-sm text-ink/40">Cargando reporte…</p>}

      {/* Stock actual (no depende del período) */}
      <Seccion icon={PackageOpen} titulo="Stock actual de insumos">
        <Table head={["Materia prima", "Unidad", "Cantidad"]}>
          {stock.map((s, i) => (
            <tr key={i} className="border-b border-sand/60">
              <td className="px-3 py-2">{s.materia_prima}</td>
              <td className="px-3 py-2 text-ink/60">{s.unidad}</td>
              <td className="px-3 py-2 font-medium">{s.cantidad_actual}</td>
            </tr>
          ))}
          {stock.length === 0 && <tr><td colSpan="3" className="px-3 py-6 text-center text-sm text-ink/40">Sin stock.</td></tr>}
        </Table>
      </Seccion>
    </div>
  );
}
