/**
 * ComplianceGapsPage — per-control gap drilldown for governance owners.
 *
 * Route: ``/app/governance/compliance/gaps?framework=soc2&period=90``
 *
 * Backed by GET /v1/metrics/compliance/gaps. Coverage owners land here from
 * the dashboard StatCard "Open Gaps" or "Review gaps" CTAs whenever the
 * widget reports gap_count > 0. The page is intentionally self-contained:
 * it does its own data fetch (no useMetricsData polling baggage) because
 * the gap drilldown is a focused investigation surface, not a live tile.
 *
 * Empty / loading / error states reuse the WidgetSkeleton / WidgetError /
 * WidgetEmpty primitives so the visual language matches the dashboard.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  ShieldCheck,
} from 'lucide-react';
import { metricsAPI } from '../../services/api';
import {
  WidgetEmpty,
  WidgetError,
  WidgetSkeleton,
} from '../../components/metrics/widgets/WidgetBase';
import {
  formatDateTime,
  formatRelativeTime,
  prettyFramework,
  shortHash,
} from '../../utils/audit.js';
import { showToast } from '../../components/Toast.jsx';

const FRAMEWORK_OPTIONS = [
  { value: 'soc2', label: 'SOC 2' },
  { value: 'iso_27001', label: 'ISO 27001' },
  { value: 'eu_ai_act', label: 'EU AI Act' },
];

const PERIOD_OPTIONS = [
  { value: '30', label: 'Last 30 days' },
  { value: '90', label: 'Last 90 days' },
  { value: '180', label: 'Last 180 days' },
];

export function changeTimelinePath(changeId) {
  const trimmed = String(changeId || '').trim();
  return trimmed ? `/brain/changes/${encodeURIComponent(trimmed)}` : null;
}

function coverageColor(value) {
  if (value >= 90) return 'text-emerald-400';
  if (value >= 70) return 'text-amber-400';
  return 'text-red-400';
}

function ProgressBar({ value }) {
  const safe = Math.max(0, Math.min(100, Number(value || 0)));
  const color = safe >= 90 ? 'bg-emerald-500' : safe >= 70 ? 'bg-amber-500' : 'bg-red-500';
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
      <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${safe}%` }} />
    </div>
  );
}

function SeverityPill({ severity }) {
  const sev = String(severity || 'recommended').toLowerCase();
  const styles =
    sev === 'critical' || sev === 'required' || sev === 'high'
      ? 'border-red-500/40 bg-red-500/10 text-red-400'
      : sev === 'recommended' || sev === 'medium'
        ? 'border-amber-500/40 bg-amber-500/10 text-amber-400'
        : 'border-border bg-surface-2/40 text-text-3';
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${styles}`}
    >
      {sev.replace(/_/g, ' ')}
    </span>
  );
}

function VerifyIntegrityModal({ open, onClose, data }) {
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  const framework = prettyFramework(data?.framework_label || data?.framework);
  const chainHash = data?.chain_hash;
  const signedAt = data?.signed_at;
  const copy = async () => {
    if (!chainHash) return;
    try {
      await navigator.clipboard.writeText(String(chainHash));
      showToast('Chain hash copied to clipboard', 'success');
    } catch {
      showToast('Unable to copy hash — your browser blocked clipboard access.', 'error');
    }
  };
  return (
    <div
      role="dialog"
      aria-modal="true"
      onClick={onClose}
      className="fixed inset-0 z-[1200] flex items-center justify-center bg-black/60 p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl border border-border bg-surface p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <div className="text-sm font-bold text-text">Verify audit integrity</div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs text-text-3 hover:text-text"
            aria-label="Close"
          >
            Close
          </button>
        </div>
        <p className="mt-3 text-xs leading-relaxed text-text-2">
          This signed audit chain proves the evidence has not been tampered with. Auditors and
          CISOs can use it as cryptographic proof of compliance state at a point in time.
        </p>
        <div className="mt-4 space-y-2 rounded-lg border border-border bg-surface-2/50 p-3 text-xs">
          <div className="flex justify-between gap-2">
            <span className="text-text-3">Framework</span>
            <span className="text-text">{framework}</span>
          </div>
          <div className="flex justify-between gap-2">
            <span className="text-text-3">Signed at</span>
            <span className="text-text">{signedAt ? formatDateTime(signedAt) : '—'}</span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-text-3">Chain hash</span>
            <span className="break-all text-right font-mono text-[10px] text-accent-2">
              {chainHash || 'Not generated'}
            </span>
          </div>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={copy}
            disabled={!chainHash}
            className="rounded-lg border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-semibold text-accent-2 hover:bg-accent/20 disabled:opacity-50"
          >
            Copy chain hash
          </button>
        </div>
      </div>
    </div>
  );
}

function GapRow({ gap }) {
  const pr = gap.pr_number;
  const repo = gap.repo_name;
  const linkBase = changeTimelinePath(gap.change_id);
  return (
    <div className="rounded-lg border border-border bg-surface-2/40 p-3 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="font-medium text-text">{gap.title || 'Compliance gap'}</div>
          {gap.reason ? <div className="mt-0.5 text-text-2">{gap.reason}</div> : null}
        </div>
        <div className="flex flex-shrink-0 items-center gap-2">
          {pr && linkBase ? (
            <Link
              to={linkBase}
              className="inline-flex items-center gap-1 rounded-full bg-accent/15 px-2 py-0.5 text-[11px] font-semibold text-accent-2 hover:bg-accent/25"
              title={`Open Change ${gap.change_id}`}
            >
              #{pr}
            </Link>
          ) : linkBase ? (
            <Link
              to={linkBase}
              className="text-[11px] font-semibold text-accent-2 hover:underline"
            >
              View change
            </Link>
          ) : null}
          <SeverityPill severity={gap.severity} />
        </div>
      </div>
      {(repo || gap.remediation || gap.first_seen_at) && (
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          {repo ? (
            <div className="text-text-3">
              <span className="text-[10px] uppercase tracking-wide">Repo</span>
              <div className="text-text-2">{repo}</div>
            </div>
          ) : null}
          {gap.remediation ? (
            <div className="text-text-3 md:col-span-2">
              <span className="text-[10px] uppercase tracking-wide">Recommended remediation</span>
              <div className="text-text-2">{gap.remediation}</div>
            </div>
          ) : null}
          {gap.first_seen_at ? (
            <div className="text-text-3">
              <span className="text-[10px] uppercase tracking-wide">First seen</span>
              <div className="text-text-2">{formatRelativeTime(gap.first_seen_at)}</div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

function ControlAccordion({ control, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  const coverage = Math.round(Number(control.coverage_pct) || 0);
  return (
    <div className="rounded-xl border border-border bg-surface">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 p-3 text-left"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-text-3">{control.control_id}</span>
            <span className="text-sm font-semibold text-text">{control.control_name}</span>
            <SeverityPill severity={control.severity} />
          </div>
          <div className="mt-1 flex items-center gap-3 text-xs text-text-2">
            <span>
              Coverage <span className={coverageColor(coverage)}>{coverage}%</span>
            </span>
            <span>
              {control.compliant_records} / {control.total_records} compliant
            </span>
            <span className="font-semibold text-amber-400">{control.gap_count} open gap{control.gap_count === 1 ? '' : 's'}</span>
          </div>
        </div>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-text-3 transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>
      <div className="px-3 pb-2">
        <ProgressBar value={coverage} />
      </div>
      {open && (
        <div className="space-y-2 border-t border-border p-3">
          {control.gaps && control.gaps.length > 0 ? (
            control.gaps.map((gap) => <GapRow key={gap.gap_id} gap={gap} />)
          ) : (
            <div className="text-xs text-text-2">No gap details returned for this control.</div>
          )}
        </div>
      )}
    </div>
  );
}

export default function ComplianceGapsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [verifyOpen, setVerifyOpen] = useState(false);

  const framework = searchParams.get('framework') || FRAMEWORK_OPTIONS[0].value;
  const period = searchParams.get('period') || '90';
  const controlIdParam = searchParams.get('control_id') || '';

  const updateParam = useCallback(
    (key, value) => {
      const next = new URLSearchParams(searchParams);
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
      setSearchParams(next, { replace: false });
    },
    [searchParams, setSearchParams],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await metricsAPI.getComplianceGaps({
        framework,
        period_days: Number(period) || 90,
        ...(controlIdParam ? { control_id: controlIdParam } : {}),
      });
      setData(result);
    } catch (err) {
      setError(
        err?.status === 403
          ? 'You do not have permission to view compliance gaps.'
          : 'Unable to load compliance gaps. Try again in a moment.',
      );
    } finally {
      setLoading(false);
    }
  }, [framework, period, controlIdParam]);

  useEffect(() => {
    load();
  }, [load]);

  const summary = data?.summary || {};
  const controls = useMemo(() => data?.controls || [], [data?.controls]);
  const frameworkLabel = prettyFramework(data?.framework_label || data?.framework || framework);
  const periodDays = Number(period) || 90;

  return (
    <div className="space-y-4 p-1">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => navigate(-1)}
            className="inline-flex items-center gap-1 rounded-full border border-border bg-surface-2/50 px-2.5 py-1 text-xs text-text-2 hover:bg-surface-2"
          >
            <ArrowLeft className="h-3 w-3" /> Back
          </button>
          <div>
            <div className="text-lg font-bold text-text">Compliance gaps</div>
            <div className="text-xs text-text-2">
              Per-control drilldown for {frameworkLabel} · last {periodDays} days
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1 text-xs text-text-2">
            <span className="text-[10px] uppercase tracking-wide text-text-3">Framework</span>
            <select
              value={framework}
              onChange={(e) => updateParam('framework', e.target.value)}
              className="rounded border border-border bg-surface px-2 py-1 text-xs text-text"
            >
              {FRAMEWORK_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1 text-xs text-text-2">
            <span className="text-[10px] uppercase tracking-wide text-text-3">Window</span>
            <select
              value={period}
              onChange={(e) => updateParam('period', e.target.value)}
              className="rounded border border-border bg-surface px-2 py-1 text-xs text-text"
            >
              {PERIOD_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>
        </div>
      </div>

      {loading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetError message={error} onRetry={load} />
      ) : data?.enabled === false ? (
        <WidgetEmpty message={data?.message || 'Compliance signals are not enabled for this environment.'} />
      ) : data?.awaiting_data === true ? (
        <WidgetEmpty message="No compliance evidence has been collected yet. Connect evidence sources or generate governed activity before reviewing gaps." />
      ) : (
        <>
          <div className="grid gap-3 rounded-xl border border-border bg-surface p-4 md:grid-cols-4">
            <div>
              <div className="text-[10px] uppercase tracking-wide text-text-3">Framework</div>
              <div className="text-base font-semibold text-text">{frameworkLabel}</div>
              <div className="text-xs text-text-3">Window: last {periodDays} days</div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wide text-text-3">Overall coverage</div>
              <div className={`text-2xl font-bold ${coverageColor(summary.overall_coverage_pct || 0)}`}>
                {Math.round(summary.overall_coverage_pct || 0)}%
              </div>
              <ProgressBar value={summary.overall_coverage_pct || 0} />
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wide text-text-3">Open gaps</div>
              <div className="text-2xl font-bold text-amber-400">{summary.gap_count || 0}</div>
              <div className="text-xs text-text-3">
                {summary.controls_with_gaps || 0} of {summary.total_controls || 0} controls
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wide text-text-3">Audit chain</div>
              {data?.signed_at ? (
                <>
                  <div className="text-sm font-semibold text-emerald-400">
                    Signed {formatRelativeTime(data.signed_at)}
                  </div>
                  <button
                    type="button"
                    onClick={() => setVerifyOpen(true)}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-accent-2 hover:underline"
                  >
                    <ShieldCheck className="h-3 w-3" /> Verify integrity
                  </button>
                </>
              ) : (
                <div className="text-xs text-text-2">No evidence yet</div>
              )}
              {data?.chain_hash ? (
                <div
                  className="mt-1 font-mono text-[10px] text-text-3 truncate"
                  title={data.chain_hash}
                >
                  {shortHash(data.chain_hash)}
                </div>
              ) : null}
            </div>
          </div>

          {data?.executive_summary ? (
            <div className="rounded-xl border border-border bg-surface-2/40 p-3 text-xs text-text-2">
              {data.executive_summary}
            </div>
          ) : null}

          {controls.length === 0 ? (
            <div className="rounded-xl border border-border bg-surface p-8">
              <div className="flex flex-col items-center gap-2 text-center">
                {Number(summary.total_controls || 0) > 0 ? (
                  <>
                    <CheckCircle2 className="h-8 w-8 text-emerald-400" />
                    <div className="text-sm font-semibold text-text">
                      All clear — no {frameworkLabel} gaps in this window.
                    </div>
                    <div className="text-xs text-text-2">
                      Brain has full coverage for the controls reviewed in the last {periodDays} days.
                    </div>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="h-8 w-8 text-text-3" />
                    <div className="text-sm font-semibold text-text">No compliance data yet</div>
                    <div className="text-xs text-text-2">
                      Once evidence or governed activity is available, per-control gaps will appear here.
                    </div>
                  </>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              {controls.map((control, idx) => (
                <ControlAccordion
                  key={control.control_id}
                  control={control}
                  defaultOpen={idx === 0}
                />
              ))}
            </div>
          )}

          {data?.remediation ? (
            <div className="rounded-xl border border-border bg-surface p-4 text-xs">
              <div className="text-sm font-semibold text-text">Recommended remediation</div>
              <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap text-[11px] text-text-2">
                {typeof data.remediation === 'string'
                  ? data.remediation
                  : JSON.stringify(data.remediation, null, 2)}
              </pre>
            </div>
          ) : null}
        </>
      )}

      <div className="pt-4 text-[11px] text-text-3">
        Need a downloadable evidence package? <Link to="/dashboard" className="inline-flex items-center gap-1 text-accent-2 hover:underline"><ExternalLink className="h-3 w-3" /> Open the Audit-Ready widget</Link>
      </div>

      <VerifyIntegrityModal open={verifyOpen} onClose={() => setVerifyOpen(false)} data={data} />
    </div>
  );
}
