import { Fragment } from "react";
import { useParams } from "react-router-dom";
import { useApi, type Run } from "../api";
import { Card, Loading, Page } from "../components/ui";

export default function RunLineage() {
  const { id = "" } = useParams();
  const { data, error } = useApi<Run>(`/runs/${id}/lineage`);
  if (!data) return <Loading error={error} />;
  const rows: [string, string | null | undefined][] = [
    ["Run", data.run_id], ["Reporting date", data.reporting_date], ["Status", data.status],
    ["Parameter version", data.parameter_version], ["Parameter set hash", data.parameter_hash],
    ["Data snapshot", data.snapshot_id], ["Opening run", data.opening_run_id],
    ["Opening date", data.opening_date], ["Created by", data.created_by], ["Created at", data.created_at],
    ["EUR to USD (presentation only)", String(data.fx_eur_usd)],
  ];
  return (
    <Page title="Run lineage" intro="Every number on screen comes from one immutable run. A rerun creates a new run; this one is reproducible from its parameter set and data snapshot.">
      <Card>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 text-sm" data-testid="lineage">
          {rows.map(([k, v]) => (<Fragment key={k}><dt className="text-ink-2">{k}</dt><dd className="num">{v ?? "–"}</dd></Fragment>))}
        </dl>
      </Card>
    </Page>
  );
}
