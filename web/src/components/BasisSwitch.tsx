import { BASIS_NAMES, useBasis } from "../context";

/** Accounting standard for the allowance figures on this screen (kept while you navigate). */
export function BasisSwitch() {
  const { basis, setBasis } = useBasis();
  return (
    <div className="flex items-center gap-1 text-xs" role="group" aria-label="Accounting standard">
      <span className="text-muted">Accounting standard</span>
      {(["ifrs9", "us_gaap"] as const).map((b) => (
        <button key={b} onClick={() => setBasis(b)} aria-pressed={basis === b}
          className={`rounded border border-line px-2 py-0.5 ${basis === b ? "bg-accent text-white" : ""}`}>
          {b === "us_gaap" ? `${BASIS_NAMES[b]} (CECL)` : BASIS_NAMES[b]}
        </button>
      ))}
    </div>
  );
}
