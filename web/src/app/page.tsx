
"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  RefreshCw,
  ShieldCheck,
  Play,
  Server,
} from "lucide-react";
import { api } from "@/lib/api";

type Scenario = {
  scenario_id: string;
  title: string;
  description: string;
};

export default function Home() {
  const [health, setHealth] = useState<any>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [investigations, setInvestigations] = useState<any[]>([]);
  const [selected, setSelected] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function loadDashboard() {
    setLoading(true);
    setError("");
    try {
      const [h, s, i] = await Promise.all([
        api.health(),
        api.scenarios(),
        api.investigations(),
      ]);
      setHealth(h);
      setScenarios(s);
      setInvestigations(Array.isArray(i) ? i : []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to connect to backend");
    } finally {
      setLoading(false);
    }
  }

  async function runInvestigation(id: string) {
    setLoading(true);
    setError("");
    setSelected(null);
    try {
      const result = await api.investigateScenario(id);
      setSelected(result);
      await loadDashboard();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Investigation failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDashboard();
  }, []);

  return (
    <main className="min-h-screen bg-[#080d18] text-slate-100">
      <header className="border-b border-slate-800 bg-[#0c1423] px-6 py-5">
        <div className="mx-auto flex max-w-7xl items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="rounded-xl bg-cyan-500/15 p-3 text-cyan-400">
              <BrainCircuit size={27} />
            </div>
            <div>
              <h1 className="text-2xl font-bold tracking-wide">NEXUS AI</h1>
              <p className="text-xs text-slate-400">
                Autonomous Incident Reconstruction & Causal Diagnosis
              </p>
            </div>
          </div>
          <button
            onClick={loadDashboard}
            className="flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm hover:bg-slate-800"
          >
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </header>

      <div className="mx-auto max-w-7xl space-y-7 px-6 py-8">
        <section>
          <p className="text-sm font-medium uppercase tracking-[0.2em] text-cyan-400">
            Incident intelligence platform
          </p>
          <h2 className="mt-2 text-3xl font-bold">
            Operations Overview
          </h2>
          <p className="mt-2 text-slate-400">
            Investigate incidents, examine causal evidence and review
            advisory remediation recommendations.
          </p>
        </section>

        {error && (
          <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-300">
            {error}
          </div>
        )}

        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Metric
            icon={<Server />}
            label="Backend Status"
            value={health?.status || "Checking"}
            detail="FastAPI connection"
          />
          <Metric
            icon={<BrainCircuit />}
            label="LLM Provider"
            value={health?.llm_provider || "—"}
            detail={health?.llm_model || "Awaiting status"}
          />
          <Metric
            icon={<Activity />}
            label="Scenarios"
            value={String(scenarios.length)}
            detail="Available test incidents"
          />
          <Metric
            icon={<ShieldCheck />}
            label="Operating Mode"
            value={health?.advisory_only ? "Advisory only" : "Unknown"}
            detail="No automatic remediation"
          />
        </section>

        {health && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
            <div className="flex items-center gap-2 font-semibold text-amber-300">
              <AlertTriangle size={18} />
              {health.mode_banner || "System operating mode"}
            </div>
            <p className="mt-2 text-sm text-slate-300">
              Data mode: {health.data_mode || "Unknown"} ·
              LLM mock: {health.llm_is_mock ? "Yes" : "No"} ·
              GCP configured: {health.gcp_configured ? "Yes" : "No"}
            </p>
          </div>
        )}

        <section>
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-xl font-bold">Incident Scenarios</h2>
              <p className="mt-1 text-sm text-slate-400">
                Select a scenario to start a backend investigation.
              </p>
            </div>
            {loading && (
              <span className="text-sm text-cyan-400">Processing...</span>
            )}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {scenarios.map((scenario) => (
              <article
                key={scenario.scenario_id}
                className="rounded-xl border border-slate-800 bg-[#101a2b] p-5 transition hover:border-cyan-500/50"
              >
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-cyan-400">
                    {scenario.scenario_id}
                  </span>
                  <Activity size={18} className="text-slate-500" />
                </div>
                <h3 className="text-lg font-semibold">{scenario.title}</h3>
                <p className="mt-2 min-h-12 text-sm leading-6 text-slate-400">
                  {scenario.description}
                </p>
                <button
                  disabled={loading}
                  onClick={() => runInvestigation(scenario.scenario_id)}
                  className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                >
                  <Play size={15} /> Investigate Incident
                </button>
              </article>
            ))}
          </div>
          {!scenarios.length && !loading && !error && (
            <p className="text-sm text-slate-400">No scenarios returned by the backend.</p>
          )}
        </section>

        <section>
          <h2 className="mb-3 text-xl font-bold">Recent Investigations</h2>
          <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#101a2b]">
            {investigations.length ? (
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="p-4">Investigation</th>
                    <th className="p-4">Title</th>
                    <th className="p-4">Status / Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {investigations.map((item, index) => (
                    <tr key={item.id || item.investigation_id || index}
                      className="border-b border-slate-800 last:border-0">
                      <td className="p-4 font-mono text-xs text-cyan-300">
                        {item.id || item.investigation_id || "—"}
                      </td>
                      <td className="p-4">{item.title || "Incident investigation"}</td>
                      <td className="p-4 text-slate-300">
                        {item.outcome || item.status || "Completed"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="p-5 text-sm text-slate-400">
                No previous investigations available.
              </p>
            )}
          </div>
        </section>

        {selected && (
          <section className="rounded-xl border border-cyan-500/30 bg-[#101a2b] p-5">
            <h2 className="text-xl font-bold text-cyan-300">
              Investigation Result
            </h2>
            <p className="mt-2 text-sm text-slate-400">
              Backend investigation response
            </p>
            <pre className="mt-4 max-h-[500px] overflow-auto rounded-lg bg-[#080d18] p-4 text-xs leading-6 text-slate-300">
              {JSON.stringify(selected, null, 2)}
            </pre>
          </section>
        )}

        <footer className="border-t border-slate-800 pt-5 text-center text-xs text-slate-500">
          NEXUS AI · Evidence-driven incident diagnosis · Advisory only
        </footer>
      </div>
    </main>
  );
}

function Metric({
  icon,
  label,
  value,
  detail,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="rounded-xl border border-slate-800 bg-[#101a2b] p-5">
      <div className="flex items-center justify-between text-slate-400">
        <span className="text-sm">{label}</span>
        <span className="text-cyan-400">{icon}</span>
      </div>
      <p className="mt-4 text-2xl font-bold capitalize">{value}</p>
      <p className="mt-1 text-xs text-slate-500">{detail}</p>
    </div>
  );
}
