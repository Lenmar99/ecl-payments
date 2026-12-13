import { useMemo } from "react";
import { marked } from "marked";
import { useApi, withParams, type WithRun } from "../api";
import { Card, Loading, Page } from "../components/ui";
import { useRunId } from "../context";

type Docs = WithRun & {
  markdown: string;
  parameters: { name: string; value: string; description: string; approved_by: string | null; approved_at: string | null }[];
};

export default function ModelDocs() {
  const runId = useRunId();
  const { data, error } = useApi<Docs>(withParams("/docs/model", { run_id: runId }));
  // the markdown is our own repository file (docs/model-documentation.md), not user input
  const html = useMemo(() => (data ? (marked.parse(data.markdown, { async: false }) as string) : ""), [data]);
  if (!data) return <Loading error={error} />;
  return (
    <Page title="Model documentation" run={data.run}>
      <Card>
        <article className="doc max-w-4xl space-y-3 text-sm" data-testid="model-docs" dangerouslySetInnerHTML={{ __html: html }} />
      </Card>
      <Card title={`Parameters in force for this run (version ${data.run.parameter_version}, hash ${data.run.parameter_hash})`}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="doc-parameters">
            <thead><tr>{["Parameter", "Description", "Value", "Approved by"].map((h) => <th key={h} className="p-1 text-left text-ink-2">{h}</th>)}</tr></thead>
            <tbody>{data.parameters.map((p) => (
              <tr key={p.name} className="border-t border-line align-top">
                <td className="whitespace-nowrap p-1 font-medium">{p.name}</td>
                <td className="p-1 text-ink-2">{p.description}</td>
                <td className="max-w-md p-1"><code className="block break-all text-xs">{p.value}</code></td>
                <td className="whitespace-nowrap p-1 text-xs">{p.approved_by ?? "–"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </Page>
  );
}
