import { createContext, useContext } from "react";
import { useSearchParams } from "react-router-dom";

export type Currency = "EUR" | "USD";

export const CurrencyContext = createContext<{ currency: Currency; setCurrency: (c: Currency) => void }>({
  currency: "EUR",
  setCurrency: () => undefined,
});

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
