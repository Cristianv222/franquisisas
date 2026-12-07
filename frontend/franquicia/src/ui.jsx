import { useEffect, useState } from "react";
import { X, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";

export function Card({ children, className = "" }) {
  return (
    <div className={`rounded-xl border border-sand/70 bg-white shadow-sm ${className}`}>
      {children}
    </div>
  );
}

export function Button({ children, variant = "primary", className = "", ...p }) {
  const base =
    "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50";
  const styles = {
    primary: "bg-brand text-white hover:bg-brand/90",
    ghost: "bg-sand/60 text-ink hover:bg-sand",
    outline: "border border-sand text-ink hover:bg-sand/40",
    danger: "bg-red-500 text-white hover:bg-red-600",
  };
  return (
    <button className={`${base} ${styles[variant]} ${className}`} {...p}>
      {children}
    </button>
  );
}

export function Field({ label, children }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-ink/60">{label}</span>
      {children}
    </label>
  );
}

export function Input({ className = "", ...p }) {
  return (
    <input
      className={`w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand ${className}`}
      {...p}
    />
  );
}

export function Select({ children, className = "", ...p }) {
  return (
    <select
      className={`w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand ${className}`}
      {...p}
    >
      {children}
    </select>
  );
}

export function Modal({ open, onClose, title, children, footer, size = "lg" }) {
  if (!open) return null;
  const w = size === "xl" ? "max-w-2xl" : size === "md" ? "max-w-md" : "max-w-lg";
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className={`w-full ${w} rounded-2xl bg-white shadow-xl`}>
        <div className="flex items-center justify-between border-b border-sand px-5 py-4">
          <h3 className="text-lg font-semibold">{title}</h3>
          <button onClick={onClose} className="rounded-lg p-1 text-ink/50 hover:bg-sand/60">
            <X size={18} />
          </button>
        </div>
        <div className="max-h-[70vh] overflow-auto px-5 py-4">{children}</div>
        {footer && (
          <div className="flex justify-end gap-2 border-t border-sand px-5 py-4">{footer}</div>
        )}
      </div>
    </div>
  );
}

export function Pill({ children, tone = "neutral" }) {
  const tones = {
    neutral: "bg-sand/70 text-ink",
    ok: "bg-green-100 text-green-700",
    warn: "bg-amber-100 text-amber-700",
    bad: "bg-red-100 text-red-700",
  };
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function Table({ head, children }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-sand text-left text-xs uppercase tracking-wide text-ink/40">
            {head.map((h) => (
              <th key={h} className="px-3 py-2 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------------------
//  Paginador: números con "…", primera/última y salto directo a cualquier página.
// ---------------------------------------------------------------------------
function ventanaPaginas(actual, total) {
  const set = new Set([1, total]);
  for (let i = actual - 2; i <= actual + 2; i++) if (i >= 1 && i <= total) set.add(i);
  const orden = [...set].sort((a, b) => a - b);
  const out = [];
  orden.forEach((n, i) => {
    if (i > 0 && n - orden[i - 1] > 1) out.push("…" + n); // clave única por hueco
    out.push(n);
  });
  return out;
}

export function Paginador({ pagina, total, onChange, deshabilitado = false }) {
  const [ir, setIr] = useState("");
  if (total <= 1) return null;

  const ver = (n) => { const x = Math.min(total, Math.max(1, n)); if (x !== pagina) onChange(x); };
  function saltar(e) {
    e.preventDefault();
    const n = parseInt(ir, 10);
    if (!isNaN(n)) ver(n);
    setIr("");
  }
  const caja = "inline-flex h-9 min-w-9 items-center justify-center rounded-lg border px-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <div className="flex flex-wrap items-center justify-center gap-3 pt-2 sm:justify-between">
      <div className="flex items-center gap-1">
        <button className={`${caja} border-sand hover:bg-sand/40`} disabled={deshabilitado || pagina <= 1} onClick={() => ver(1)} title="Primera página"><ChevronsLeft size={16} /></button>
        <button className={`${caja} border-sand hover:bg-sand/40`} disabled={deshabilitado || pagina <= 1} onClick={() => ver(pagina - 1)} title="Anterior"><ChevronLeft size={16} /></button>
        {ventanaPaginas(pagina, total).map((n) =>
          typeof n === "string" ? (
            <span key={n} className="hidden px-1 text-ink/40 sm:inline">…</span>
          ) : (
            <button key={n} disabled={deshabilitado} onClick={() => ver(n)}
              className={`${caja} ${n === pagina ? "border-brand bg-brand text-white" : "border-sand hover:bg-sand/40 hidden sm:inline-flex"}`}>{n}</button>
          )
        )}
        <button className={`${caja} border-sand hover:bg-sand/40`} disabled={deshabilitado || pagina >= total} onClick={() => ver(pagina + 1)} title="Siguiente"><ChevronRight size={16} /></button>
        <button className={`${caja} border-sand hover:bg-sand/40`} disabled={deshabilitado || pagina >= total} onClick={() => ver(total)} title="Última página"><ChevronsRight size={16} /></button>
      </div>
      <form onSubmit={saltar} className="flex items-center gap-2 text-sm text-ink/60">
        <span>Página <b className="text-ink">{pagina}</b> de {total}</span>
        <span className="text-ink/30">·</span>
        <label className="flex items-center gap-1.5">Ir a
          <input type="number" min="1" max={total} value={ir} onChange={(e) => setIr(e.target.value)} placeholder="N.º"
            className="h-9 w-20 rounded-lg border border-sand bg-white px-2 text-center text-sm outline-none focus:border-brand" />
        </label>
        <button type="submit" disabled={ir === ""} className="h-9 rounded-lg bg-sand/60 px-3 text-sm font-medium text-ink hover:bg-sand disabled:opacity-40">Ir</button>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------
//  Rango de fechas "desde / hasta" sin restricciones que estorben:
//  - puedes cambiar cualquiera de las dos en cualquier orden;
//  - si una pasa a la otra, la otra se mueve con ella (nunca queda un rango al revés);
//  - se aplica solo, un instante después de dejar de escribir y solo con fechas completas.
// ---------------------------------------------------------------------------
const fechaValida = (v) => v === "" || (/^\d{4}-\d{2}-\d{2}$/.test(v) && v >= "2000-01-01" && v <= "2100-12-31");

export function RangoFechas({ desde, hasta, onChange, obligatorio = false }) {
  const [d, setD] = useState(desde);
  const [h, setH] = useState(hasta);
  useEffect(() => { setD(desde); setH(hasta); }, [desde, hasta]);

  useEffect(() => {
    if (d === desde && h === hasta) return;
    if (!fechaValida(d) || !fechaValida(h)) return;
    if (obligatorio && (!d || !h)) return;
    const t = setTimeout(() => onChange(d, h), 500);
    return () => clearTimeout(t);
  }, [d, h]);

  const cambiaDesde = (v) => { setD(v); if (v && h && v > h) setH(v); };
  const cambiaHasta = (v) => { setH(v); if (v && d && v < d) setD(v); };
  const campo = "w-full rounded-lg border border-sand bg-white px-3 py-2 text-sm outline-none focus:border-brand";

  return (
    <>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink/60">Desde</span>
        <input type="date" value={d} onChange={(e) => cambiaDesde(e.target.value)} className={campo} /></label>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink/60">Hasta</span>
        <input type="date" value={h} onChange={(e) => cambiaHasta(e.target.value)} className={campo} /></label>
    </>
  );
}
