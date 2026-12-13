import { Fragment } from "react";
import { useParams } from "react-router-dom";
import { useApi } from "../api";
import { Card, Loading, Page } from "../components/ui";

type R = { replay_id: string; parameter_version: string; parameter_hash: string; snapshot_id: string; from_date: string; to_date: string };

export default function ReplayLineage() {
  const { id = "" } = useParams();
  const { data, error } = useApi<R>(`/replay?replay_id=${encodeURIComponent(id)}`);
  if (!data) return <Loading error={error} />;
  const rows: [string, string][] = [["Replay", data.replay_id], ["Period", `${data.from_date} to ${data.to_date}`],
    ["Parameter version", data.parameter_version], ["Parameter set hash", data.parameter_hash], ["Data snapshot", data.snapshot_id]];
  return (
    <Page title="Replay lineage" intro="A replay values the trade receivables book at every month-end with one parameter set on one data snapshot; rerunning `make replay` reproduces it.">
      <Card><dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 text-sm" data-testid="replay-lineage">
        {rows.map(([k, v]) => <Fragment key={k}><dt className="text-ink-2">{k}</dt><dd className="num">{v}</dd></Fragment>)}
      </dl></Card>
    </Page>
  );
}
