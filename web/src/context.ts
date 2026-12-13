import { createContext, useContext } from "react";
import { useSearchParams } from "react-router-dom";

export type Currency = "EUR" | "USD";

export const CurrencyContext = createContext<{ currency: Currency; setCurrency: (c: Currency) => void }>({
  currency: "EUR",
  setCurrency: () => undefined,
});

/** Accounting standard for the allowance: IFRS 9 or US GAAP (CECL). */
export type Basis = "ifrs9" | "us_gaap";
export const BASIS_NAMES: Record<Basis, string> = { ifrs9: "IFRS 9", us_gaap: "US GAAP" };
export const BasisContext = createContext<{ basis: Basis; setBasis: (b: Basis) => void }>({
  basis: "ifrs9",
  setBasis: () => undefined,
});

export function useBasis() {
  return useContext(BasisContext);
}

export type Role = "analyst" | "approver" | "viewer";
export const UserContext = createContext<{ user: string; role: Role; setUser: (u: string) => void }>({
  user: "viewer",
  role: "viewer",
  setUser: () => undefined,
});

export function useUser() {
  return useContext(UserContext);
}

const ACTIONS: Record<Role, string[]> = {
  viewer: ["read"],
  analyst: ["read", "run", "stress", "propose_overlay", "renew_overlay", "request_parameter_change", "export"],
  approver: ["read", "approve_overlay", "reject_overlay", "approve_parameter_change", "export"],
};

/** Mirrors the server's role check, to hide controls the user may not use (the API enforces it). */
export function useCan(action: string) {
  const { role } = useUser();
  return ACTIONS[role].includes(action);
}

export function useCurrency() {
  return useContext(CurrencyContext);
}

/** The run selected in the URL (?run=...). Null means "latest closing run". */
export function useRunId(): string | null {
  const [params] = useSearchParams();
  return params.get("run");
}

/** Keep ?run= when navigating between screens. */
export function useRunLink() {
  const run = useRunId();
  return (to: string) => {
    if (!run) return to;
    return to.includes("?") ? `${to}&run=${run}` : `${to}?run=${run}`;
  };
}
