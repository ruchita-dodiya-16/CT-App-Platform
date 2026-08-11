/**
 * Executive Intelligence widget surface.
 *
 * Six purely additive widgets that consume the new
 * ``/v1/metrics/governance/*`` endpoints and the ``/v1/compliance/verify-chain``
 * proxy. Every widget honours the same three-state contract used by the
 * existing ``ComplianceGovernanceWidgets``:
 *
 *   1. ``enabled === false`` → "Compliance signals not enabled" empty state.
 *   2. ``awaiting_data === true`` → soft "awaiting AI activity" CTA.
 *   3. populated → render the visualisation.
 *
 * Each widget pairs with a deep-dive modal in
 * ``ExecutiveIntelligenceModals.jsx``. The modal is opened by clicking the
 * widget body; closing is handled via Esc + overlay click. Modals reuse
 * ``CytoscapeGraph`` only where the deep-dive needs the relationship view
 * (Risk Heatmap, Deployment Outcomes); the others are tabular for clarity.
 */

import React, { useEffect, useMemo, useState } from 'react';
import PropTypes from 'prop-types';
import {
  AlertOctagon,
  CheckCircle2,
  FileLock,
  Grid as GridIcon,
  Rocket,
  ShieldCheck,
  Undo2,
  X,
} from 'lucide-react';
import { complianceAPI } from '../../../services/api';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { showToast } from '../../Toast.jsx';
import { fmtPct } from '../../../utils/formatters';
import { WidgetEmpty, WidgetError, WidgetSkeleton } from './WidgetBase';

const INTEGRATIONS_HREF = '/app/integrations';
const AWAITING_CTA =
  'No governance signals for this widget yet. Connect GitHub, upload evidence, or generate IDE/agent activity to populate it.';

function isDisabled(data) {
  return data && data.enabled === false;
}

function isAwaiting(data) {
  return data && data.enabled !== false && data.awaiting_data === true;
}

function DisabledState({ data }) {
  return (
    <WidgetEmpty
      message={data?.message || 'Compliance signals not enabled for this environment.'}
    />
  );
}

DisabledState.propTypes = { data: PropTypes.object };

function AwaitingState({ message = AWAITING_CTA }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
      <WidgetEmpty message={message} />
      <a
        href={INTEGRATIONS_HREF}
        className="rounded-full border border-accent/40 px-3 py-1 text-[11px] font-semibold text-accent-2 transition-colors hover:bg-accent/15"
      >
        Open integrations
      </a>
    </div>
  );
}

AwaitingState.propTypes = { message: PropTypes.string };

function valueColor(score) {
  if (score >= 90) return 'text-emerald-400';
  if (score >= 70) return 'text-amber-400';
  return 'text-red-400';
}

function ModalShell({ open, onClose, title, subtitle, children, wide = false }) {
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      onClick={onClose}
      className="fixed inset-0 z-[1200] flex items-start justify-center overflow-y-auto bg-black/60 p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className={`my-12 w-full ${wide ? 'max-w-5xl' : 'max-w-3xl'} rounded-2xl border border-border bg-surface p-5 shadow-2xl`}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <div className="text-sm font-bold text-text">{title}</div>
            {subtitle ? <div className="text-xs text-text-2">{subtitle}</div> : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-full p-1 text-text-3 hover:bg-surface-2"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

ModalShell.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  title: PropTypes.string.isRequired,
  subtitle: PropTypes.string,
  children: PropTypes.node,
  wide: PropTypes.bool,
};

// ──────────────────────────────────────────────────────────────────────
// 1. AI Trust Score
// ──────────────────────────────────────────────────────────────────────

function TrustScoreModal({ open, onClose, data }) {
  const components = data?.components || {};
  const weights = data?.weights || {};
  const totals = data?.totals || {};
  const driverRows = [
    {
      label: 'Compliance coverage',
      value: components.coverage_pct,
      weight: weights.coverage_pct,
      hint: 'Brain compliance_coverage in the period',
      formatter: (v) => `${Number(v || 0).toFixed(1)}%`,
    },
    {
      label: 'Human oversight rate',
      value: (components.oversight_rate || 0) * 100,
      weight: weights.oversight_rate,
      hint: 'Fraction of AI-authored changes with a human review',
      formatter: (v) => `${Number(v || 0).toFixed(1)}%`,
    },
    {
      label: 'Verify pass rate',
      value: (components.verify_pass_rate || 0) * 100,
      weight: weights.verify_pass_rate,
      hint: 'Advisory verifications returning PASS in the period',
      formatter: (v) => `${Number(v || 0).toFixed(1)}%`,
    },
    {
      label: 'Inverse rollback rate',
      value: 100 - (components.rollback_rate || 0) * 100,
      weight: weights.rollback_rate,
      hint: 'Higher is better — fewer reverted / discarded AI PRs',
      formatter: (v) => `${Number(v || 0).toFixed(1)}%`,
    },
  ];
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="AI Trust Score breakdown"
      subtitle={`Score ${data?.score ?? '—'} · grade ${data?.grade ?? '—'} · period ${data?.period_days ?? 30}d`}
    >
      <p className="mb-4 text-xs leading-relaxed text-text-2">
        The AI Trust Score is a deterministic blend of four governance signals.
        Each driver is weighted as shown below — there is no ML inference here, so
        an auditor can reproduce the number from the inputs in the table.
      </p>
      <div className="overflow-hidden rounded-lg border border-border">
        <table className="w-full text-xs">
          <thead className="bg-surface-2 text-text-2">
            <tr>
              <th className="px-3 py-2 text-left">Driver</th>
              <th className="px-3 py-2 text-right">Value</th>
              <th className="px-3 py-2 text-right">Weight</th>
              <th className="px-3 py-2 text-right">Contribution</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {driverRows.map((row) => (
              <tr key={row.label}>
                <td className="px-3 py-2 text-text">
                  <div className="font-semibold">{row.label}</div>
                  <div className="text-[10px] text-text-3">{row.hint}</div>
                </td>
                <td className="px-3 py-2 text-right font-mono">{row.formatter(row.value)}</td>
                <td className="px-3 py-2 text-right">{Math.round((row.weight || 0) * 100)}%</td>
                <td className="px-3 py-2 text-right font-mono">
                  {Math.round((Number(row.value || 0) * Number(row.weight || 0)) * 10) / 10}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
        <div className="rounded-lg border border-border bg-surface-2/50 p-3">
          <div className="text-[10px] text-text-3">Advisories in window</div>
          <div className="text-lg font-bold text-text">{totals.advisories ?? 0}</div>
        </div>
        <div className="rounded-lg border border-border bg-surface-2/50 p-3">
          <div className="text-[10px] text-text-3">AI-authored PRs in window</div>
          <div className="text-lg font-bold text-text">{totals.ai_authored_prs ?? 0}</div>
        </div>
      </div>
    </ModalShell>
  );
}

TrustScoreModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
};

export function AITrustScoreWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const framework = settings.framework || 'soc2';
  const { data, loading, error, refetch } = useMetricsData('getTrustScore', {
    period_days: periodDays,
    framework,
  });
  const [modalOpen, setModalOpen] = useState(false);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) return <DisabledState data={data} />;
  if (isAwaiting(data)) return <AwaitingState />;

  const score = Number(data?.score ?? 0);
  const grade = data?.grade ?? '—';
  const oversight = (data?.components?.oversight_rate ?? 0) * 100;
  const verifyPass = (data?.components?.verify_pass_rate ?? 0) * 100;
  const coverage = data?.components?.coverage_pct ?? 0;
  const rollback = (data?.components?.rollback_rate ?? 0) * 100;

  return (
    <>
      <button
        type="button"
        onClick={() => setModalOpen(true)}
        className="flex h-full w-full flex-col gap-3 p-4 text-left transition-colors hover:bg-surface-2/30"
        title="See score breakdown"
      >
        <div className="flex items-center gap-2 text-text-2">
          <ShieldCheck className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">AI Trust Score</span>
        </div>
        <div className="flex items-end gap-3">
          <span className={`text-5xl font-bold ${valueColor(score)}`}>{score}</span>
          <span className="mb-2 text-lg font-semibold text-text-2">/ 100</span>
          <span className="mb-2 rounded-full border border-border px-2 py-0.5 text-xs text-text-2">
            Grade {grade}
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          <div>
            <div className="text-text-3">Coverage</div>
            <div className="font-semibold text-text">{coverage.toFixed(0)}%</div>
          </div>
          <div>
            <div className="text-text-3">Oversight</div>
            <div className="font-semibold text-text">{oversight.toFixed(0)}%</div>
          </div>
          <div>
            <div className="text-text-3">Verify pass</div>
            <div className="font-semibold text-text">{verifyPass.toFixed(0)}%</div>
          </div>
          <div>
            <div className="text-text-3">Rollback</div>
            <div className="font-semibold text-text">{rollback.toFixed(0)}%</div>
          </div>
        </div>
        <div className="mt-auto text-[10px] text-text-3">
          {periodDays}d window · click for breakdown
        </div>
      </button>
      <TrustScoreModal open={modalOpen} onClose={() => setModalOpen(false)} data={data} />
    </>
  );
}

AITrustScoreWidget.propTypes = { settings: PropTypes.object };

// ──────────────────────────────────────────────────────────────────────
// 2. Agent rollback rate
// ──────────────────────────────────────────────────────────────────────

function AgentRollbackModal({ open, onClose, data }) {
  const items = data?.items || [];
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="Agent rollback breakdown"
      subtitle={`Period ${data?.period_days ?? 30}d · ${items.length} agents`}
    >
      <div className="overflow-hidden rounded-lg border border-border">
        <table className="w-full text-xs">
          <thead className="bg-surface-2 text-text-2">
            <tr>
              <th className="px-3 py-2 text-left">Agent</th>
              <th className="px-3 py-2 text-right">Authored</th>
              <th className="px-3 py-2 text-right">Reverted</th>
              <th className="px-3 py-2 text-right">Rollback rate</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.map((item) => {
              const pct = (item.rollback_rate || 0) * 100;
              const color = pct >= 30 ? 'text-red-400' : pct >= 10 ? 'text-amber-400' : 'text-emerald-400';
              return (
                <tr key={item.agent_id}>
                  <td className="px-3 py-2 font-mono text-text">{item.agent_id}</td>
                  <td className="px-3 py-2 text-right text-text">{item.authored_count}</td>
                  <td className="px-3 py-2 text-right text-text">{item.revert_count}</td>
                  <td className={`px-3 py-2 text-right font-semibold ${color}`}>{pct.toFixed(1)}%</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </ModalShell>
  );
}

AgentRollbackModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
};

export function AgentRollbackRateWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const { data, loading, error, refetch } = useMetricsData('getAgentRollbackRate', {
    period_days: periodDays,
  });
  const [modalOpen, setModalOpen] = useState(false);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) return <DisabledState data={data} />;
  if (isAwaiting(data)) return <AwaitingState />;

  const items = data?.items || [];
  const top = items.slice(0, 5);
  return (
    <>
      <button
        type="button"
        onClick={() => setModalOpen(true)}
        className="flex h-full w-full flex-col gap-2 p-4 text-left transition-colors hover:bg-surface-2/30"
      >
        <div className="flex items-center gap-2 text-text-2">
          <Undo2 className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">Agent Rollback Rate</span>
        </div>
        <div className="space-y-1">
          {top.map((item) => {
            const pct = (item.rollback_rate || 0) * 100;
            const color = pct >= 30 ? 'bg-red-500' : pct >= 10 ? 'bg-amber-500' : 'bg-emerald-500';
            return (
              <div key={item.agent_id} className="flex items-center gap-2 text-xs">
                <span className="w-32 truncate font-mono text-text">{item.agent_id}</span>
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-surface-2">
                  <div className={`h-full ${color}`} style={{ width: `${Math.min(pct, 100)}%` }} />
                </div>
                <span className="w-12 text-right font-semibold text-text">{pct.toFixed(0)}%</span>
              </div>
            );
          })}
          {items.length === 0 ? (
            <div className="text-xs text-text-3">No agent activity in window.</div>
          ) : null}
        </div>
        <div className="mt-auto text-[10px] text-text-3">
          {items.length} agents · click for full table
        </div>
      </button>
      <AgentRollbackModal open={modalOpen} onClose={() => setModalOpen(false)} data={data} />
    </>
  );
}

AgentRollbackRateWidget.propTypes = { settings: PropTypes.object };

// ──────────────────────────────────────────────────────────────────────
// 3. Risk heatmap
// ──────────────────────────────────────────────────────────────────────

function heatmapColor(value) {
  if (value >= 70) return 'bg-red-500/80 text-white';
  if (value >= 50) return 'bg-amber-500/80 text-white';
  if (value >= 30) return 'bg-amber-400/40 text-text';
  if (value > 0) return 'bg-emerald-500/40 text-text';
  return 'bg-surface-2 text-text-3';
}

function RiskHeatmapModal({ open, onClose, data }) {
  const repos = data?.repos || [];
  const agents = data?.agents || [];
  const cells = data?.cells || [];
  const lookup = useMemo(() => {
    const m = new Map();
    for (const c of cells) m.set(`${c.repo}::${c.agent}`, c);
    return m;
  }, [cells]);
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="Governance risk heatmap"
      subtitle={`Period ${data?.period_days ?? 30}d · ${repos.length} repos × ${agents.length} agents`}
      wide
    >
      <p className="mb-3 text-xs text-text-2">
        Cell value = round(0.5·gap_density + 0.3·(1-oversight) + 0.2·rollback)·100. Hover a
        cell to see the underlying drivers.
      </p>
      <div className="overflow-x-auto">
        <table className="min-w-full border-collapse text-xs">
          <thead>
            <tr>
              <th className="sticky left-0 z-10 bg-surface px-2 py-2 text-left text-text-2">Repo \\ Agent</th>
              {agents.map((a) => (
                <th key={a} className="px-2 py-2 text-left font-mono text-text-2">{a}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {repos.map((repo) => (
              <tr key={repo}>
                <td className="sticky left-0 z-10 bg-surface px-2 py-1 font-mono text-text">{repo}</td>
                {agents.map((agent) => {
                  const cell = lookup.get(`${repo}::${agent}`);
                  const v = cell?.value ?? 0;
                  return (
                    <td
                      key={agent}
                      title={cell ? `gap ${(cell.gap_density * 100).toFixed(0)}% · oversight ${(cell.oversight_rate * 100).toFixed(0)}% · rollback ${(cell.rollback_rate * 100).toFixed(0)}%` : 'no data'}
                      className={`px-2 py-1 text-center font-semibold ${heatmapColor(v)}`}
                    >
                      {cell ? v : '·'}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </ModalShell>
  );
}

RiskHeatmapModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
};

export function GovernanceRiskHeatmapWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const framework = settings.framework || 'soc2';
  const { data, loading, error, refetch } = useMetricsData('getRiskHeatmap', {
    period_days: periodDays,
    framework,
  });
  const [modalOpen, setModalOpen] = useState(false);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) return <DisabledState data={data} />;
  if (isAwaiting(data)) {
    return (
      <AwaitingState message="No repo-by-agent heatmap yet. GitHub and Brain data are connected; this widget needs IDE or agent provenance activity to build the matrix." />
    );
  }

  const cells = data?.cells || [];
  const high = cells.filter((c) => c.value >= 70);
  const medium = cells.filter((c) => c.value >= 50 && c.value < 70);
  const repos = data?.repos || [];
  const agents = data?.agents || [];

  return (
    <>
      <button
        type="button"
        onClick={() => setModalOpen(true)}
        className="flex h-full w-full flex-col gap-2 p-4 text-left transition-colors hover:bg-surface-2/30"
      >
        <div className="flex items-center gap-2 text-text-2">
          <GridIcon className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">Risk Heatmap</span>
        </div>
        <div className="grid grid-cols-3 gap-3 text-xs">
          <div>
            <div className="text-text-3">High risk cells</div>
            <div className={`text-2xl font-bold ${high.length ? 'text-red-400' : 'text-emerald-400'}`}>
              {high.length}
            </div>
          </div>
          <div>
            <div className="text-text-3">Medium risk cells</div>
            <div className={`text-2xl font-bold ${medium.length ? 'text-amber-400' : 'text-emerald-400'}`}>
              {medium.length}
            </div>
          </div>
          <div>
            <div className="text-text-3">Coverage</div>
            <div className="text-2xl font-bold text-text">
              {repos.length}×{agents.length}
            </div>
          </div>
        </div>
        <div className="mt-auto text-[10px] text-text-3">
          Click for full heatmap · hover for drivers
        </div>
      </button>
      <RiskHeatmapModal open={modalOpen} onClose={() => setModalOpen(false)} data={data} />
    </>
  );
}

GovernanceRiskHeatmapWidget.propTypes = { settings: PropTypes.object };

// ──────────────────────────────────────────────────────────────────────
// 4. Policy violations trend
// ──────────────────────────────────────────────────────────────────────

function PolicyViolationsModal({ open, onClose, data }) {
  const series = data?.series || [];
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="Policy violations trend"
      subtitle={`Period ${data?.period_days ?? 30}d · ${series.length} day buckets`}
      wide
    >
      <div className="overflow-hidden rounded-lg border border-border">
        <table className="w-full text-xs">
          <thead className="bg-surface-2 text-text-2">
            <tr>
              <th className="px-3 py-2 text-left">Day</th>
              <th className="px-3 py-2 text-right">Block</th>
              <th className="px-3 py-2 text-right">Warn</th>
              <th className="px-3 py-2 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {series.map((row) => (
              <tr key={row.day}>
                <td className="px-3 py-2 font-mono text-text">{row.day}</td>
                <td className="px-3 py-2 text-right text-red-400">{row.block}</td>
                <td className="px-3 py-2 text-right text-amber-400">{row.warn}</td>
                <td className="px-3 py-2 text-right font-semibold text-text">{row.block + row.warn}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </ModalShell>
  );
}

PolicyViolationsModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
};

export function PolicyViolationsTrendWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const { data, loading, error, refetch } = useMetricsData('getPolicyViolations', {
    period_days: periodDays,
  });
  const [modalOpen, setModalOpen] = useState(false);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) return <DisabledState data={data} />;
  if (isAwaiting(data)) return <AwaitingState />;

  const series = data?.series || [];
  const totals = data?.totals || { block: 0, warn: 0 };
  const max = Math.max(1, ...series.map((s) => s.block + s.warn));
  return (
    <>
      <button
        type="button"
        onClick={() => setModalOpen(true)}
        className="flex h-full w-full flex-col gap-2 p-4 text-left transition-colors hover:bg-surface-2/30"
      >
        <div className="flex items-center gap-2 text-text-2">
          <AlertOctagon className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">Policy Violations Trend</span>
        </div>
        <div className="flex items-end gap-1 h-20">
          {series.map((s) => {
            const total = s.block + s.warn;
            const blockH = (s.block / max) * 100;
            const warnH = (s.warn / max) * 100;
            return (
              <div key={s.day} className="flex h-full flex-1 flex-col justify-end" title={`${s.day}: ${s.block} block / ${s.warn} warn`}>
                <div className="bg-amber-500/70" style={{ height: `${warnH}%` }} />
                <div className="bg-red-500/80" style={{ height: `${blockH}%` }} />
                {total === 0 ? <div className="bg-surface-2 h-px" /> : null}
              </div>
            );
          })}
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <div>
            <div className="text-text-3">Total block</div>
            <div className="text-lg font-bold text-red-400">{totals.block}</div>
          </div>
          <div>
            <div className="text-text-3">Total warn</div>
            <div className="text-lg font-bold text-amber-400">{totals.warn}</div>
          </div>
        </div>
      </button>
      <PolicyViolationsModal open={modalOpen} onClose={() => setModalOpen(false)} data={data} />
    </>
  );
}

PolicyViolationsTrendWidget.propTypes = { settings: PropTypes.object };

// ──────────────────────────────────────────────────────────────────────
// 5. Deployment outcomes
// ──────────────────────────────────────────────────────────────────────

function DeploymentOutcomesModal({ open, onClose, data }) {
  const items = data?.items || [];
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="Deployment outcomes"
      subtitle={`Period ${data?.period_days ?? 30}d · ${items.length} deployments`}
      wide
    >
      <div className="overflow-hidden rounded-lg border border-border">
        <table className="w-full text-xs">
          <thead className="bg-surface-2 text-text-2">
            <tr>
              <th className="px-3 py-2 text-left">PR</th>
              <th className="px-3 py-2 text-left">Repo</th>
              <th className="px-3 py-2 text-left">Outcome</th>
              <th className="px-3 py-2 text-left">Env</th>
              <th className="px-3 py-2 text-right">Deployed</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.map((row) => (
              <tr key={row.pr_run_id}>
                <td className="px-3 py-2 font-mono text-text">#{row.pr_number}</td>
                <td className="px-3 py-2 font-mono text-text">{row.repo}</td>
                <td className="px-3 py-2 text-text">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      row.outcome === 'reverted'
                        ? 'bg-red-500/20 text-red-400'
                        : row.outcome === 'deployed'
                          ? 'bg-emerald-500/20 text-emerald-400'
                          : 'bg-accent/15 text-accent-2'
                    }`}
                  >
                    {row.outcome}
                  </span>
                </td>
                <td className="px-3 py-2 text-text-2">{row.deployment_environment || '—'}</td>
                <td className="px-3 py-2 text-right text-text-3">{row.deployed_at || row.merged_at || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </ModalShell>
  );
}

DeploymentOutcomesModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
};

export function DeploymentGovernanceOutcomeWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const { data, loading, error, refetch } = useMetricsData('getDeploymentOutcomes', {
    period_days: periodDays,
    limit: 50,
  });
  const [modalOpen, setModalOpen] = useState(false);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) return <DisabledState data={data} />;
  if (isAwaiting(data)) return <AwaitingState />;

  const items = data?.items || [];
  const counts = items.reduce(
    (acc, x) => {
      acc[x.outcome] = (acc[x.outcome] || 0) + 1;
      return acc;
    },
    {},
  );

  return (
    <>
      <button
        type="button"
        onClick={() => setModalOpen(true)}
        className="flex h-full w-full flex-col gap-2 p-4 text-left transition-colors hover:bg-surface-2/30"
      >
        <div className="flex items-center gap-2 text-text-2">
          <Rocket className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">Deployment Outcomes</span>
        </div>
        <div className="grid grid-cols-3 gap-3 text-xs">
          <div>
            <div className="text-text-3">Deployed</div>
            <div className="text-2xl font-bold text-emerald-400">{counts.deployed || 0}</div>
          </div>
          <div>
            <div className="text-text-3">Merged</div>
            <div className="text-2xl font-bold text-accent-2">{counts.merged || 0}</div>
          </div>
          <div>
            <div className="text-text-3">Reverted</div>
            <div className={`text-2xl font-bold ${counts.reverted ? 'text-red-400' : 'text-text-2'}`}>
              {counts.reverted || 0}
            </div>
          </div>
        </div>
        <div className="mt-auto text-[10px] text-text-3">
          {items.length} recent · click for full list
        </div>
      </button>
      <DeploymentOutcomesModal open={modalOpen} onClose={() => setModalOpen(false)} data={data} />
    </>
  );
}

DeploymentGovernanceOutcomeWidget.propTypes = { settings: PropTypes.object };

// ──────────────────────────────────────────────────────────────────────
// 6. Audit chain integrity
// ──────────────────────────────────────────────────────────────────────

function AuditChainModal({ open, onClose, result, loading, onVerify }) {
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title="Audit chain integrity"
      subtitle="Re-verify the per-org Merkle log and capture a fresh receipt."
    >
      <p className="mb-3 text-xs leading-relaxed text-text-2">
        Pressing <em>Verify chain now</em> recomputes every audit row's hash and
        confirms each row's <code>prev_hash</code> matches the previous row. Any
        break is reported with the offending row id, expected, and observed
        hash so an auditor can investigate.
      </p>
      <div className="mb-4 flex items-center gap-2">
        <button
          type="button"
          onClick={onVerify}
          disabled={loading}
          className="rounded-lg border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-semibold text-accent-2 hover:bg-accent/20 disabled:opacity-50"
        >
          {loading ? 'Verifying…' : 'Verify chain now'}
        </button>
        {result?.valid ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-semibold text-emerald-400">
            <CheckCircle2 className="h-3 w-3" /> chain intact
          </span>
        ) : null}
      </div>
      {result ? (
        <div className="space-y-2 rounded-lg border border-border bg-surface-2/50 p-3 text-xs">
          <div className="flex justify-between">
            <span className="text-text-3">Verified rows</span>
            <span className="font-mono text-text">{result.verified_rows ?? 0}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-text-3">Break count</span>
            <span className={`font-mono ${result.break_count ? 'text-red-400' : 'text-text'}`}>
              {result.break_count ?? 0}
            </span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-text-3">Chain hash</span>
            <span className="break-all text-right font-mono text-[10px] text-accent-2">
              {result.chain_hash || result.verified_chain_hash || '—'}
            </span>
          </div>
          {Array.isArray(result.breaks) && result.breaks.length ? (
            <div className="mt-3 max-h-40 overflow-auto rounded border border-red-500/40 bg-red-500/5 p-2 text-[10px] text-red-300">
              {result.breaks.map((b, idx) => (
                <div key={idx} className="font-mono">
                  row {b.row_id}: {b.reason || 'mismatch'}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </ModalShell>
  );
}

AuditChainModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  result: PropTypes.object,
  loading: PropTypes.bool,
  onVerify: PropTypes.func.isRequired,
};

export function AuditChainIntegrityWidget() {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const verify = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await complianceAPI.verifyChain();
      setResult(data);
      if (!data?.valid) {
        showToast(`Chain has ${data?.break_count || 0} break(s)`, 'error');
      } else {
        showToast('Audit chain intact', 'success');
      }
    } catch (e) {
      setError(e?.message || 'Verification failed');
      if (e?.status === 503) {
        // Compliance Brain off — degrade gracefully.
        setResult({ enabled: false, message: 'Brain compliance is disabled.' });
      } else {
        showToast(e?.message || 'Verification failed', 'error');
      }
    } finally {
      setLoading(false);
    }
  };

  if (result?.enabled === false) return <DisabledState data={result} />;

  const lastValid = result?.valid;
  const lastBreaks = result?.break_count ?? 0;
  const verifiedRows = result?.verified_rows ?? 0;

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex h-full w-full flex-col gap-2 p-4 text-left transition-colors hover:bg-surface-2/30"
      >
        <div className="flex items-center gap-2 text-text-2">
          <FileLock className="h-4 w-4" />
          <span className="text-xs uppercase tracking-wide">Audit Chain Integrity</span>
        </div>
        {result ? (
          <>
            <div className="flex items-baseline gap-2">
              <span
                className={`text-3xl font-bold ${lastValid ? 'text-emerald-400' : 'text-red-400'}`}
              >
                {lastValid ? 'Intact' : `${lastBreaks} break${lastBreaks === 1 ? '' : 's'}`}
              </span>
            </div>
            <div className="text-xs text-text-2">{verifiedRows} rows verified</div>
          </>
        ) : (
          <div className="text-xs text-text-2">Not yet verified — open to run check.</div>
        )}
        {error ? <div className="text-[10px] text-red-400">{error}</div> : null}
        <div className="mt-auto text-[10px] text-text-3">
          Click to open verifier · {fmtPct(0)} drift target
        </div>
      </button>
      <AuditChainModal
        open={open}
        onClose={() => setOpen(false)}
        result={result}
        loading={loading}
        onVerify={verify}
      />
    </>
  );
}
