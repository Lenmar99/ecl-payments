import { useEffect, useState } from "react";
import { HashRouter, NavLink, Route, Routes, useNavigate, useSearchParams } from "react-router-dom";
import { DEMO, request, setApiUser, useApi, type Run } from "./api";
import { BasisContext, CurrencyContext, UserContext, useRunLink, useUser, type Basis, type Currency, type Role } from "./context";
import AuditLog from "./pages/AuditLog";
import Bases from "./pages/Bases";
import ModelDocs from "./pages/ModelDocs";
import Capital from "./pages/Capital";
import ClassDrill from "./pages/ClassDrill";
import Counterparties from "./pages/Counterparties";
import Merchant from "./pages/Merchant";
import MerchantLiability from "./pages/MerchantLiability";
import Monitoring from "./pages/Monitoring";
import Overlays from "./pages/Overlays";
import Overview from "./pages/Overview";
import Receivables from "./pages/Receivables";
import Reconciliation from "./pages/Reconciliation";
import ReplayLineage from "./pages/ReplayLineage";
import RunLineage from "./pages/RunLineage";
import Scenarios from "./pages/Scenarios";
import StressLab from "./pages/StressLab";

const SCREENS: [string, string][] = [
  ["/", "Overview"],
  ["/merchant-liability", "Merchant liability"],
  ["/capital", "Capital book"],
  ["/receivables", "Receivables"],
  ["/counterparties", "Counterparties"],
  ["/scenarios", "Scenarios"],
  ["/overlays", "Overlays"],
  ["/stress", "Stress lab"],
  ["/reconciliation", "Reconciliation"],
  ["/bases", "IFRS 9 vs US GAAP"],
  ["/monitoring", "Model monitoring"],
];
const GOVERNANCE: [string, string][] = [
  ["/documentation", "Model documentation"],
  ["/audit", "Audit log"],
];

function Shell({ currency, setCurrency }: { currency: Currency; setCurrency: (c: Currency) => void }) {
  const link = useRunLink();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const runs = useApi<Run[]>("/runs?limit=50");
  const choices = (runs.data ?? []).filter((r) => r.status === "succeeded");
  return (
    <div className="grid min-h-screen grid-cols-1 md:grid-cols-[220px_1fr]">
      <nav className="border-b border-line bg-surface p-4 md:border-b-0 md:border-r" aria-label="Screens">
        <div className="mb-4 text-sm font-semibold">
          ECL Payments
          <div className="font-normal text-muted">Hybrid expected credit loss</div>
        </div>
        <ul className="flex flex-wrap gap-1 md:block md:space-y-0.5">
          {[...SCREENS, ...GOVERNANCE].map(([to, name]) => (
            <li key={to}>
              <NavLink to={link(to)} end={to === "/"}
                className={({ isActive }) => `block rounded px-2 py-1 text-sm ${isActive ? "bg-accent text-white" : "text-ink-2 hover:bg-page"}`}>
                {name}
              </NavLink>
            </li>
          ))}
        </ul>
        <div className="mt-6 space-y-3 text-xs">
          {DEMO ? (
            <p className="rounded border border-line bg-page p-2 text-ink-2" role="note">
              Read-only demo: a static snapshot of the latest closing run on synthetic data, seen as a viewer.
              Running, approving and stress testing need the full app (see the README).
            </p>
          ) : <UserSwitch />}
          {!DEMO && <label className="block text-ink-2">Run
            <select className="mt-1 w-full rounded border border-line bg-page px-1 py-1 text-ink" value={sp.get("run") ?? ""}
              onChange={(e) => { const p = new URLSearchParams(sp); if (e.target.value) p.set("run", e.target.value); else p.delete("run"); nav({ search: p.toString() }); }}>
              <option value="">Latest closing run</option>
              {choices.map((r) => <option key={r.run_id} value={r.run_id}>{r.reporting_date} · {r.parameter_version} · {r.run_id.slice(-8)}</option>)}
            </select>
          </label>}
          <div className="flex gap-1" role="group" aria-label="Currency">
            {(["EUR", "USD"] as const).map((c) => (
              <button key={c} onClick={() => setCurrency(c)} aria-pressed={currency === c}
                className={`rounded border border-line px-2 py-0.5 ${currency === c ? "bg-accent text-white" : ""}`}>{c}</button>
            ))}
          </div>
          <p className="text-muted">USD shown at the run's presentation rate; stored values are EUR.</p>
        </div>
      </nav>
      <main className="min-w-0 p-4 md:p-6" key={useUser().user}>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/class/:cls" element={<ClassDrill />} />
          <Route path="/merchant-liability" element={<MerchantLiability />} />
          <Route path="/merchants/:id" element={<Merchant />} />
          <Route path="/capital" element={<Capital />} />
          <Route path="/receivables" element={<Receivables />} />
          <Route path="/counterparties" element={<Counterparties />} />
          <Route path="/scenarios" element={<Scenarios />} />
          <Route path="/overlays" element={<Overlays />} />
          <Route path="/stress" element={<StressLab />} />
          <Route path="/reconciliation" element={<Reconciliation />} />
          <Route path="/bases" element={<Bases />} />
          <Route path="/monitoring" element={<Monitoring />} />
          <Route path="/runs/:id" element={<RunLineage />} />
          <Route path="/documentation" element={<ModelDocs />} />
          <Route path="/audit" element={<AuditLog />} />
          <Route path="/replays/:id" element={<ReplayLineage />} />
        </Routes>
      </main>
    </div>
  );
}

function UserSwitch() {
  const { user, role, setUser } = useUser();
  const users = useApi<{ user: string; role: Role }[]>("/users");
  return (
    <label className="block text-ink-2">Acting as
      <select className="mt-1 w-full rounded border border-line bg-page px-1 py-1 text-ink" value={user}
        aria-label="acting user" onChange={(e) => setUser(e.target.value)}>
        {(users.data ?? [{ user, role }]).map((u) => <option key={u.user} value={u.user}>{u.user} ({u.role})</option>)}
      </select>
    </label>
  );
}

function readStoredUser(): string {
  if (DEMO) return "viewer";
  try {
    return localStorage.getItem("ecl-user") ?? "viewer";
  } catch {
    return "viewer";
  }
}

export default function App() {
  const [currency, setCurrency] = useState<Currency>("USD");
  const [basis, setBasis] = useState<Basis>("ifrs9");
  const [user, setUserState] = useState(() => {
    const u = readStoredUser();
    setApiUser(u);
    return u;
  });
  const [role, setRole] = useState<Role>("viewer");
  useEffect(() => {
    request<{ role: Role }>("/me").then((m) => setRole(m.role)).catch(() => setRole("viewer"));
  }, [user]);
  const setUser = (u: string) => {
    setApiUser(u);
    try {
      localStorage.setItem("ecl-user", u);
    } catch {
      /* storage unavailable: keep the choice for this session only */
    }
    setUserState(u);
  };
  return (
    <UserContext.Provider value={{ user, role, setUser }}>
      <CurrencyContext.Provider value={{ currency, setCurrency }}>
        <BasisContext.Provider value={{ basis, setBasis }}>
          <HashRouter>
            <Shell currency={currency} setCurrency={setCurrency} />
          </HashRouter>
        </BasisContext.Provider>
      </CurrencyContext.Provider>
    </UserContext.Provider>
  );
}
