import { useApi } from "../api";
import { Card, Loading, Page, Status } from "../components/ui";

type Audit = {
  chain: { intact: boolean; first_broken_event: number | null; events: number };
  events: { event_id: number; occurred_at: string; user_name: string; action: string; entity: string;
    entity_id: string | null; before_value: string | null; after_value: string | null; event_hash: string }[];
};

export default function AuditLog() {
  const { data, error } = useApi<Audit>("/audit?limit=200");
  if (!data) return <Loading error={error} />;
  const { chain } = data;
  return (
    <Page title="Audit log" intro="Append-only and hash-chained: each event's hash covers its content and the previous event's hash, so editing or deleting any event breaks the chain. The chain is verified every time this page loads.">
      <Card>
        <p className="text-sm" data-testid="chain-status">
          <Status ok={chain.intact}>
            {chain.intact ? `Chain intact: ${chain.events.toLocaleString("en-GB")} events verified` : `Chain broken at event ${chain.first_broken_event}`}
          </Status>
        </p>
      </Card>
      <Card title="Latest 200 events">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="audit-events">
            <thead><tr>{["#", "When (UTC)", "User", "Action", "Entity", "Change", "Hash"].map((h) => <th key={h} className="p-1 text-left text-ink-2">{h}</th>)}</tr></thead>
            <tbody>{data.events.map((e) => (
              <tr key={e.event_id} className="border-t border-line align-top">
                <td className="num p-1">{e.event_id}</td>
                <td className="num whitespace-nowrap p-1">{e.occurred_at.slice(0, 19)}</td>
                <td className="p-1">{e.user_name}</td>
                <td className="p-1">{e.action}</td>
                <td className="p-1">{e.entity} {e.entity_id ?? ""}</td>
                <td className="max-w-md p-1 text-xs text-ink-2"><span className="line-clamp-2 break-all">{e.after_value ?? ""}</span></td>
                <td className="num p-1 text-xs text-muted">{e.event_hash.slice(0, 12)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </Page>
  );
}
