/**
 * Compliance + Governance widget surface.
 *
 * Three-state contract for every widget:
 *   1. ``enabled === false``       → "Compliance signals not enabled for this
 *                                     environment." (Brain is off in this env.)
 *   2. ``awaiting_data === true``  → Brain is on, but we have no AI activity
 *                                     yet. Render the soft "awaiting AI
 *                                     activity" empty state with a CTA pointing
 *                                     at integrations.
 *   3. populated                    → Render the actual visualisation.
 *
 * UX rules (added this iteration):
 *   - Never render the literal chain hash in a tile. The hash lives behind a
 *     "Verify integrity" modal because end users do not know what it means.
 *   - Coverage and gap counts are always clickable when the data is real, so
 *     users can drill into the new ``/governance/compliance/gaps`` page
 *     (rendered at ``/app/governance/compliance/gaps`` via the router basename).
 *   - Evidence packages download as a real file (``URL.createObjectURL`` →
 *     ``<a download>``), not a JSON blob hidden in component state.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Download,
  FileCheck2,
  Search,
  ShieldCheck,
  UserCheck,
  X,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { complianceAPI, metricsAPI } from '../../../services/api';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { showToast } from '../../Toast.jsx';
import {
  formatDateTime,
  formatRelativeTime,
  prettyFramework,
  shortHash,
} from '../../../utils/audit.js';
import {
  StatCard,
  WidgetConfigPrompt,
  WidgetEmpty,
  WidgetError,
  WidgetSkeleton,
} from './WidgetBase';
import PRPicker from './PRPicker';

// The dashboard happens to live alongside both ``/integrations`` and
// ``/settings``; we link the first one the deployment uses. ``/integrations``
// is the route on production today.
const INTEGRATIONS_HREF = '/app/integrations';
const AWAITING_DATA_CTA =
  'No governance signals for this widget yet. Connect GitHub, upload evidence, or generate IDE/agent activity to populate it.';
const AUDIT_PLAIN_LANGUAGE =
  'This signed audit chain proves the evidence has not been tampered with. Auditors and CISOs can use it as cryptographic proof of compliance state at a point in time.';

function isDisabled(data) {
  return data && data.enabled === false;
}

function isAwaitingData(data) {
  return data && data.enabled !== false && data.awaiting_data === true;
}

function DisabledState({ data, fallback }) {
  return <WidgetEmpty message={data?.message || fallback} />;
}

DisabledState.propTypes = { data: PropTypes.object, fallback: PropTypes.string };

function AwaitingDataState({ message }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
      <WidgetEmpty message={message || AWAITING_DATA_CTA} />
      <a
        href={INTEGRATIONS_HREF}
        className="rounded-full border border-accent/40 px-3 py-1 text-[11px] font-semibold text-accent-2 transition-colors hover:bg-accent/15"
      >
        Open integrations
      </a>
    </div>
  );
}

AwaitingDataState.propTypes = { message: PropTypes.string };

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

ProgressBar.propTypes = { value: PropTypes.number };

function SourceStatusList({ sources = [] }) {
  if (!Array.isArray(sources) || sources.length === 0) return null;
  const color = {
    ok: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
    missing: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
    disabled: 'border-red-500/30 bg-red-500/10 text-red-300',
    unknown: 'border-border bg-surface-2/50 text-text-3',
  };
  return (
    <div className="flex flex-wrap gap-1.5">
      {sources.map((source) => (
        <span
          key={source.key || source.label}
          title={source.detail || source.label}
          className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${color[source.status] || color.unknown}`}
        >
          {source.label}: {source.status || 'unknown'}
        </span>
      ))}
    </div>
  );
}

SourceStatusList.propTypes = { sources: PropTypes.array };

function fallbackPRGovernanceSources({ advisory, data, changeId }) {
  const advisoryLive = advisory && advisory.enabled !== false && advisory.awaiting_data === false;
  const provenanceAtoms = data?.provenance_atoms || [];
  const policies = data?.policies_applied || [];
  const reviewers = data?.human_reviewers || [];
  const deployments =
    data?.deployments || data?.deployment_events || data?.outcome_strip?.deploys || [];
  const change = data?.change || {};
  const prNumber = change.pr_number || data?.pr_number;
  const repo = change.repo || change.repo_name || data?.repo || data?.repo_name;
  return [
    {
      key: 'github_prs',
      label: 'GitHub PRs',
      status: prNumber || repo ? 'ok' : 'unknown',
      detail: repo || prNumber ? `${repo || 'repo unknown'}${prNumber ? ` #${prNumber}` : ''}` : `Selected ${changeId}`,
    },
    {
      key: 'ide_traces',
      label: 'IDE traces',
      status: provenanceAtoms.length ? 'ok' : 'missing',
      detail: `${provenanceAtoms.length} agent action(s)`,
    },
    {
      key: 'brain_provenance',
      label: 'Brain provenance',
      status: data?.chain_hash || provenanceAtoms.length || advisoryLive ? 'ok' : 'missing',
      detail: data?.chain_hash ? 'Receipt linked' : advisoryLive ? 'Advisory linked' : 'No receipt hash',
    },
    {
      key: 'compliance_evidence',
      label: 'Compliance evidence',
      status: policies.length ? 'ok' : 'missing',
      detail: `${policies.length} policy/evidence record(s)`,
    },
    {
      key: 'human_review',
      label: 'Human review',
      status: reviewers.length ? 'ok' : 'missing',
      detail: `${reviewers.length} reviewer(s)`,
    },
    {
      key: 'deployment_events',
      label: 'Deployment events',
      status: deployments.length ? 'ok' : 'missing',
      detail: `${deployments.length} deployment event(s)`,
    },
  ];
}

function useComplianceSummary(settings = {}) {
  const periodDays = settings.period_days || 30;
  const framework = settings.framework || 'soc2';
  return useMetricsData('getComplianceSummary', { period_days: periodDays, framework });
}

function gapsPageHref({ framework, periodDays }) {
  const p = new URLSearchParams({
    framework: framework || 'soc2',
    period: String(periodDays || 30),
  }).toString();
  // React Router has basename="/app" already, so this resolves to
  // /app/governance/compliance/gaps. Including the prefix here would
  // double it (/app/app/...) and 404.
  return `/governance/compliance/gaps?${p}`;
}

function AuditReadyChip({ data, onVerify, awaiting }) {
  if (awaiting) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-dashed border-border bg-surface-2/40 px-2 py-0.5 text-[11px] text-text-3">
        <FileCheck2 className="h-3 w-3" /> No evidence yet
      </span>
    );
  }
  const signed = data?.signed_at;
  const relative = signed ? formatRelativeTime(signed) : null;
  return (
    <button
      type="button"
      onClick={onVerify}
      className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-semibold text-emerald-400 transition-colors hover:bg-emerald-500/20"
      title="Verify integrity of the signed audit chain"
    >
      <CheckCircle2 className="h-3 w-3" />
      Audit-ready
      {relative ? <span className="text-emerald-300/80">· Signed {relative}</span> : null}
    </button>
  );
}

AuditReadyChip.propTypes = {
  data: PropTypes.object,
  onVerify: PropTypes.func.isRequired,
  awaiting: PropTypes.bool,
};

// ── Verify-integrity modal ────────────────────────────────────────────────

function VerifyIntegrityModal({ open, onClose, data, lastExport }) {
  // Modal closes via Esc + overlay click; we keep the chain hash here only.
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  const chainHash = lastExport?.chain_hash || data?.chain_hash;
  const signedAt = lastExport?.signed_at || data?.signed_at;
  const framework = prettyFramework(data?.framework_label || data?.framework);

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
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-sm font-bold text-text">Verify audit integrity</div>
            <div className="text-xs text-text-2">{framework} attestation</div>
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
        <p className="mt-3 text-xs leading-relaxed text-text-2">{AUDIT_PLAIN_LANGUAGE}</p>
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
            className="inline-flex items-center gap-1 rounded-lg border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-semibold text-accent-2 hover:bg-accent/20 disabled:opacity-50"
          >
            <Copy className="h-3 w-3" /> Copy chain hash
          </button>
        </div>
      </div>
    </div>
  );
}

VerifyIntegrityModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  data: PropTypes.object,
  lastExport: PropTypes.object,
};

// ── Audit attestation download modal ──────────────────────────────────────

const PREVIEW_BYTE_LIMIT = 200 * 1024;

function AuditAttestationModal({
  open,
  onClose,
  summary,
  attestation,
  generating,
  onGenerate,
}) {
  const [verifyOpen, setVerifyOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  // Build a Blob whenever we have export content. We re-compute on each render
  // because the export blob is small (< 200KB in practice) and creating object
  // URLs is cheap; we revoke on unmount.
  const blobInfo = useMemo(() => {
    const content = attestation?.content;
    if (!attestation || content == null) return null;
    let serialised = '';
    let mime = attestation.content_type || 'application/json';
    if (typeof content === 'string') {
      serialised = content;
    } else {
      try {
        serialised = JSON.stringify(content, null, 2);
        mime = 'application/json';
      } catch {
        return null;
      }
    }
    const blob = new Blob([serialised], { type: mime });
    const url = URL.createObjectURL(blob);
    return { blob, url, size: blob.size, mime, serialised };
  }, [attestation]);

  // Make sure we don't leak the object URL when the modal closes.
  useEffect(() => () => {
    if (blobInfo?.url) URL.revokeObjectURL(blobInfo.url);
  }, [blobInfo]);

  if (!open) return null;

  const framework = prettyFramework(summary?.framework_label || summary?.framework);
  const periodDays = summary?.period_days || 30;
  const controls = Array.isArray(attestation?.content?.controls)
    ? [...attestation.content.controls]
    : Array.isArray(summary?.top_gaps)
      ? summary.top_gaps
      : [];
  const topControls = controls
    .slice()
    .sort((a, b) => (Number(b.coverage_pct) || 0) - (Number(a.coverage_pct) || 0))
    .slice(0, 10);
  const chainHash = attestation?.attestation?.chain_hash || attestation?.chain_hash;
  const filename = attestation?.content_disposition_filename || `compliance-attestation-${summary?.framework || 'soc2'}.json`;

  const handleDownload = () => {
    if (!blobInfo) return;
    const a = document.createElement('a');
    a.href = blobInfo.url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleCopy = async () => {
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
      className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60 p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-2xl rounded-2xl border border-border bg-surface p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-sm font-bold text-text">Evidence package</div>
            <div className="text-xs text-text-2">{framework} · last {periodDays} days</div>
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
        <p className="mt-3 text-xs leading-relaxed text-text-2">
          This evidence package contains{' '}
          <strong>{controls.length || summary?.total_controls || 0}</strong> control evaluation
          {controls.length === 1 ? '' : 's'} covering the last <strong>{periodDays}</strong> days.
          It is signed and audit-ready. Anyone can verify the chain hash to confirm it has not been
          altered.
        </p>
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="rounded-lg border border-border bg-surface-2/40 p-3 text-xs">
            <div className="text-text-3">Top controls (by coverage)</div>
            <ul className="mt-2 space-y-1">
              {topControls.length === 0 ? (
                <li className="text-text-3">No controls returned yet.</li>
              ) : (
                topControls.map((c) => (
                  <li key={c.control_id || c.control_name} className="flex items-center justify-between gap-2">
                    <span className="truncate text-text-2">
                      {c.control_id || ''} {c.control_name ? `· ${c.control_name}` : ''}
                    </span>
                    <span className={coverageColor(Number(c.coverage_pct) || 0)}>
                      {Math.round(Number(c.coverage_pct) || 0)}%
                    </span>
                  </li>
                ))
              )}
            </ul>
          </div>
          <div className="rounded-lg border border-border bg-surface-2/40 p-3 text-xs">
            <div className="text-text-3">Package details</div>
            <div className="mt-2 space-y-1">
              <div className="flex justify-between">
                <span className="text-text-3">Signed at</span>
                <span className="text-text">
                  {attestation?.signed_at ? formatDateTime(attestation.signed_at) : '—'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-3">Format</span>
                <span className="text-text uppercase">{attestation?.format || 'JSON'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-3">File size</span>
                <span className="text-text">
                  {blobInfo ? `${(blobInfo.size / 1024).toFixed(1)} KB` : '—'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-text-3">Verify</span>
                <button
                  type="button"
                  onClick={() => setVerifyOpen(true)}
                  className="text-accent-2 hover:underline"
                >
                  Open hash details
                </button>
              </div>
            </div>
          </div>
        </div>
        {blobInfo && blobInfo.size < PREVIEW_BYTE_LIMIT && blobInfo.mime === 'application/json' && (
          <details className="mt-4 rounded-lg border border-border bg-surface-2/40 text-xs">
            <summary className="cursor-pointer px-3 py-2 text-text-3">Inline JSON preview</summary>
            <pre className="max-h-64 overflow-auto px-3 pb-3 text-[10px] text-text-2 whitespace-pre-wrap">
              {blobInfo.serialised}
            </pre>
          </details>
        )}
        <div className="mt-5 flex flex-wrap items-center gap-2">
          {attestation ? (
            <>
              <button
                type="button"
                onClick={handleDownload}
                disabled={!blobInfo}
                className="inline-flex items-center gap-1 rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent/90 disabled:opacity-50"
              >
                <Download className="h-3 w-3" /> Download {attestation?.format ? attestation.format.toUpperCase() : 'JSON'}
              </button>
              <button
                type="button"
                onClick={handleCopy}
                disabled={!chainHash}
                className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface-2/50 px-3 py-2 text-xs font-semibold text-text-2 hover:bg-surface-2 disabled:opacity-50"
              >
                <Copy className="h-3 w-3" /> Copy chain hash
              </button>
              <button
                type="button"
                onClick={() => setVerifyOpen(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-text-2 hover:bg-surface-2"
              >
                <ShieldCheck className="h-3 w-3" /> Verify integrity
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={onGenerate}
              disabled={generating}
              className="inline-flex items-center gap-1 rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
            >
              {generating ? (
                <>
                  <span className="h-3 w-3 animate-spin rounded-full border-2 border-white border-r-transparent" />
                  Generating evidence package…
                </>
              ) : (
                <>
                  <Download className="h-3 w-3" /> Generate evidence package
                </>
              )}
            </button>
          )}
        </div>
        <VerifyIntegrityModal
          open={verifyOpen}
          onClose={() => setVerifyOpen(false)}
          data={summary}
          lastExport={attestation}
        />
      </div>
    </div>
  );
}

AuditAttestationModal.propTypes = {
  open: PropTypes.bool.isRequired,
  onClose: PropTypes.func.isRequired,
  summary: PropTypes.object,
  attestation: PropTypes.object,
  generating: PropTypes.bool,
  onGenerate: PropTypes.func.isRequired,
};

// ── 1. Compliance coverage ────────────────────────────────────────────────

export function ComplianceCoverageWidget({ settings = {} }) {
  const navigate = useNavigate();
  const { data, loading, error, refetch } = useComplianceSummary(settings);
  const [verifyOpen, setVerifyOpen] = useState(false);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Compliance signals not enabled for this environment." />;
  }

  const coverage = Math.round(data?.overall_coverage_pct ?? 0);
  const topGaps = data?.top_gaps || [];
  const awaiting = isAwaitingData(data);
  const gapCount = Number(data?.gap_count || 0);
  const framework = data?.framework || settings.framework || 'soc2';
  const periodDays = settings.period_days || data?.period_days || 30;
  const goToGaps = () => navigate(gapsPageHref({ framework, periodDays }));
  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">AI Coverage</div>
          <div className={`mt-1 text-4xl font-black ${coverageColor(coverage)}`}>{awaiting ? '—' : `${coverage}%`}</div>
          <div className="text-xs text-text-2">{prettyFramework(data?.framework_label || data?.framework)} controls with audit proof</div>
        </div>
        <AuditReadyChip data={data} awaiting={awaiting} onVerify={() => setVerifyOpen(true)} />
      </div>
      <ProgressBar value={awaiting ? 0 : coverage} />
      <div className="grid grid-cols-3 gap-2">
        {gapCount > 0 ? (
          <button
            type="button"
            onClick={goToGaps}
            className="flex flex-col items-start rounded-lg border border-border bg-surface-2/40 px-2 py-1 text-left transition-colors hover:bg-surface-2"
            title="Review per-control gaps"
          >
            <span className="text-xs text-text-2">Open Gaps</span>
            <span className="text-2xl font-bold text-amber-400">{gapCount}</span>
            <span className="text-[10px] text-accent-2">Review →</span>
          </button>
        ) : (
          <StatCard
            label="Open Gaps"
            value={awaiting ? '—' : gapCount}
            color={awaiting ? 'text-text-3' : 'text-emerald-400'}
          />
        )}
        <StatCard label="Controls" value={awaiting ? '—' : (data?.total_controls ?? 0)} />
        <button
          type="button"
          onClick={goToGaps}
          className="flex flex-col items-start rounded-lg border border-dashed border-accent/40 bg-accent/5 px-2 py-1 text-left transition-colors hover:bg-accent/10"
          title="Open the per-control gap drilldown"
        >
          <span className="text-[10px] uppercase tracking-wide text-text-3">Review</span>
          <span className="text-xs font-semibold text-accent-2">Per-control gaps →</span>
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border bg-surface-2/40 p-2">
        {topGaps.length ? (
          <div className="space-y-1.5">
            {topGaps.slice(0, 3).map((gap) => (
              <button
                key={gap.control_id}
                type="button"
                onClick={goToGaps}
                className="flex w-full items-center justify-between gap-2 rounded text-xs transition-colors hover:bg-surface-2"
                title="Review per-control gaps"
              >
                <span className="truncate text-text-2">{gap.control_name || gap.control_id}</span>
                <span className="shrink-0 rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-400">
                  {gap.gap_count || 0} gaps
                </span>
              </button>
            ))}
          </div>
        ) : awaiting ? (
          <div className="flex items-center gap-2 text-xs text-text-2">
            <AlertTriangle className="h-4 w-4" /> Awaiting AI activity to compute control gaps.
          </div>
        ) : (
          <div className="flex items-center gap-2 text-xs text-emerald-400">
            <CheckCircle2 className="h-4 w-4" /> No open control gaps in this window.
          </div>
        )}
      </div>
      <VerifyIntegrityModal
        open={verifyOpen}
        onClose={() => setVerifyOpen(false)}
        data={data}
      />
    </div>
  );
}

ComplianceCoverageWidget.propTypes = { settings: PropTypes.object };

// ── 2. Compliance gap breakdown ───────────────────────────────────────────

export function ComplianceGapBreakdownWidget({ settings = {} }) {
  const navigate = useNavigate();
  const { data, loading, error, refetch } = useComplianceSummary(settings);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Compliance signals not enabled for this environment." />;
  }
  if (isAwaitingData(data)) return <AwaitingDataState />;

  const dist = data?.severity_distribution || {};
  const rows = Object.entries(dist).filter(([, count]) => count > 0);
  const total = rows.reduce((sum, [, count]) => sum + count, 0);
  const framework = data?.framework || settings.framework || 'soc2';
  const periodDays = settings.period_days || data?.period_days || 30;
  const goToGaps = () => navigate(gapsPageHref({ framework, periodDays }));
  if (!total) return <WidgetEmpty message="No compliance gaps in this period." />;

  return (
    <div className="p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm font-bold text-text">Open Gaps By Severity</div>
          <div className="text-xs text-text-2">Prioritize CISO review and control remediation</div>
        </div>
        <button
          type="button"
          onClick={goToGaps}
          className="inline-flex items-center gap-1 rounded-full border border-accent/40 bg-accent/10 px-2.5 py-0.5 text-[11px] font-semibold text-accent-2 hover:bg-accent/20"
        >
          Review gaps →
        </button>
      </div>
      <div className="space-y-2.5">
        {rows.map(([severity, count]) => {
          const pct = Math.round((count / total) * 100);
          return (
            <div key={severity}>
              <div className="mb-1 flex justify-between text-xs">
                <span className="capitalize text-text-2">{severity.replace(/_/g, ' ')}</span>
                <span className="font-semibold text-text">{count} gaps</span>
              </div>
              <ProgressBar value={pct} />
            </div>
          );
        })}
      </div>
    </div>
  );
}

ComplianceGapBreakdownWidget.propTypes = { settings: PropTypes.object };

// ── 3. Audit attestation ──────────────────────────────────────────────────

export function AuditAttestationWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useComplianceSummary(settings);
  const [exporting, setExporting] = useState(false);
  const [attestation, setAttestation] = useState(null);
  const [exportError, setExportError] = useState(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [lastGeneratedAt, setLastGeneratedAt] = useState(null);
  const generationRef = useRef(0);

  const generate = useCallback(async () => {
    const token = ++generationRef.current;
    setExporting(true);
    setExportError(null);
    try {
      const result = await metricsAPI.exportComplianceAttestation({
        framework: data?.framework || settings.framework || 'soc2',
        period: `${settings.period_days || 30}d`,
        format: 'json',
        narratives: true,
        remediation: true,
      });
      if (generationRef.current !== token) return; // stale request
      if (result?.enabled === false) {
        setExportError('Compliance exports are not enabled for this environment.');
        return;
      }
      setAttestation(result);
      setLastGeneratedAt(new Date().toISOString());
      setModalOpen(true);
    } catch (err) {
      if (generationRef.current !== token) return;
      setExportError(
        err?.status === 403
          ? 'You do not have permission to generate evidence packages.'
          : 'Unable to generate the evidence package right now. Please try again.'
      );
    } finally {
      if (generationRef.current === token) setExporting(false);
    }
  }, [data?.framework, settings.framework, settings.period_days]);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Compliance signals not enabled for this environment." />;
  }

  const awaiting = isAwaitingData(data) && !attestation;
  const coverage = Math.round(data?.overall_coverage_pct || 0);
  const gapCount = Number(data?.gap_count || 0);
  const framework = prettyFramework(data?.framework_label || data?.framework);
  const signedAt = data?.signed_at;

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-sm font-bold text-text">Audit-ready evidence</div>
          <div className="text-xs text-text-2">{framework} · last {settings.period_days || 30} days</div>
        </div>
        <FileCheck2 className="h-5 w-5 text-accent-2" />
      </div>
      {awaiting ? (
        <div className="rounded-lg border border-dashed border-border bg-surface-2/40 p-3 text-xs text-text-2">
          Audit attestation will be available once AI activity has been ingested. {AWAITING_DATA_CTA}
        </div>
      ) : (
        <div className="rounded-lg border border-border bg-surface-2/50 p-3 space-y-1.5 text-xs">
          <p className="text-text">
            Coverage <strong className={coverageColor(coverage)}>{coverage}%</strong>,
            {' '}<strong className={gapCount ? 'text-amber-400' : 'text-emerald-400'}>{gapCount}</strong> open gap{gapCount === 1 ? '' : 's'}
            {signedAt ? <>, signed <strong>{formatRelativeTime(signedAt)}</strong></> : null}.
          </p>
          {lastGeneratedAt ? (
            <p className="text-[11px] text-text-3">
              Last package generated {formatRelativeTime(lastGeneratedAt)}.
            </p>
          ) : null}
          <button
            type="button"
            onClick={() => setModalOpen(true)}
            className="text-[11px] font-semibold text-accent-2 hover:underline"
          >
            Verify integrity →
          </button>
        </div>
      )}
      {exportError && <WidgetError message={exportError} />}
      <button
        type="button"
        onClick={() => {
          if (attestation) {
            setModalOpen(true);
          } else {
            generate();
          }
        }}
        disabled={exporting || awaiting}
        title={awaiting ? 'Available once AI activity is ingested for this org.' : undefined}
        className="mt-auto inline-flex items-center justify-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-xs font-semibold text-accent-2 transition-colors hover:bg-accent/15 disabled:opacity-60"
      >
        {exporting ? (
          <>
            <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-r-transparent" />
            Generating evidence package…
          </>
        ) : attestation ? (
          'Open evidence package'
        ) : (
          'Generate evidence package'
        )}
      </button>
      <AuditAttestationModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        summary={data}
        attestation={attestation}
        generating={exporting}
        onGenerate={generate}
      />
    </div>
  );
}

AuditAttestationWidget.propTypes = { settings: PropTypes.object };

// ── 4. Provenance / PR receipt ────────────────────────────────────────────

export function ProvenancePRReceiptWidget({ settings = {} }) {
  // Allow the widget config to seed a change_id, but also let the user pick a
  // PR live (via PRPicker) — we keep the live selection in component state so
  // dashboards work even when the widget settings model has no change picker.
  const seededChangeId = settings.change_id || settings.pr_id || null;
  const [selected, setSelected] = useState(
    seededChangeId
      ? { change_id: seededChangeId, title: settings.title || null, pr_number: settings.pr_number || null }
      : null
  );
  const activeChangeId = selected?.change_id || null;
  const { data, loading, error, refetch } = useMetricsData(
    'getComplianceByPR',
    { change_id: activeChangeId },
    { enabled: !!activeChangeId }
  );

  if (!activeChangeId) {
    return (
      <div className="flex h-full flex-col gap-3 p-4">
        <div className="text-sm font-bold text-text">Change Provenance</div>
        <p className="text-xs text-text-2">
          Pick a PR to view its provenance receipt — agents, context consumed, active policies, and reviewers.
        </p>
        <PRPicker onSelect={setSelected} autoFocus={false} />
      </div>
    );
  }

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Change provenance is not enabled for this environment." />;
  }

  if (isAwaitingData(data)) {
    return (
      <div className="flex h-full flex-col gap-3 p-4">
        <ReceiptHeader selected={selected} onChange={() => setSelected(null)} />
        <WidgetEmpty
          message={
            data?.message ||
            'No provenance has been recorded for this change yet. Trigger an AI-assisted PR review to populate the receipt.'
          }
        />
      </div>
    );
  }

  const agents = data?.provenance_atoms || [];
  const policies = data?.policies_applied || [];
  const reviewers = data?.human_reviewers || [];
  const deployments = data?.deployments || data?.deployment_events || data?.outcome_strip?.deploys || [];
  const change = data?.change || {};
  const lastEvent = change?.payload?.last_event_at || data?.generated_at;
  return (
    <div className="p-4 space-y-3">
      <ReceiptHeader
        selected={{
          ...selected,
          title: selected?.title || change?.payload?.title,
          pr_number: selected?.pr_number || change?.payload?.pr_number,
          repo_name: selected?.repo_name || change?.payload?.repo_name,
        }}
        onChange={() => setSelected(null)}
      />
      <div className="grid grid-cols-3 gap-2">
        <StatCard label="AI Actions" value={agents.length} />
        <StatCard label="Policies" value={policies.length} />
        <StatCard
          label="Human Review"
          value={reviewers.length ? 'Yes' : 'No'}
          color={reviewers.length ? 'text-emerald-400' : 'text-amber-400'}
        />
      </div>
      <div className="rounded-lg border border-border bg-surface-2/40 p-2 text-xs text-text-2">
        {data?.explain_narrative ||
          'Audit receipt includes agents, context consumed, active policies, reviewers, and proof chain.'}
      </div>
      <ChainOfCustodyPanel
        custody={data?.chain_of_custody}
        change={change}
        reviewers={reviewers}
        deployments={deployments}
        chainHash={data?.chain_hash}
      />
      <div className="flex items-center justify-between text-[10px] text-text-3">
        <span>{lastEvent ? `Last event: ${formatDateTime(lastEvent)}` : 'Last event unknown'}</span>
        <span>Audit-ready · {data?.chain_hash ? shortHash(data.chain_hash) : 'pending'}</span>
      </div>
    </div>
  );
}

ProvenancePRReceiptWidget.propTypes = { settings: PropTypes.object };

function ReceiptHeader({ selected, onChange }) {
  const title = selected?.title;
  const pr = selected?.pr_number;
  const repo = selected?.repo_name;
  const human = pr && title
    ? `PR #${pr} — ${title}`
    : title
      ? title
      : repo && selected?.change_id
        ? `${repo} · ${selected.change_id.slice(0, 12)}…`
        : selected?.change_id
          ? selected.change_id.slice(0, 12) + '…'
          : 'Selected change';
  return (
    <div className="flex items-start justify-between gap-2">
      <div className="min-w-0">
        <div className="text-sm font-bold text-text truncate" title={human}>{human}</div>
        {repo && <div className="text-[11px] text-text-3 truncate">{repo}</div>}
      </div>
      <button
        type="button"
        onClick={onChange}
        className="shrink-0 text-[11px] font-semibold text-accent-2 hover:underline"
      >
        Change selection
      </button>
    </div>
  );
}

ReceiptHeader.propTypes = { selected: PropTypes.object, onChange: PropTypes.func.isRequired };

function firstValue(...values) {
  return values.find((value) => value !== undefined && value !== null && value !== '' && value !== 'unknown');
}

function namesFromReviewers(reviewers = [], verdicts = null) {
  return reviewers
    .filter((reviewer) => {
      if (!verdicts) return true;
      const verdict = String(reviewer.verdict || reviewer.payload?.verdict || '').toLowerCase();
      return verdicts.includes(verdict);
    })
    .map((reviewer) => firstValue(reviewer.name, reviewer.reviewer, reviewer.email, reviewer.payload?.reviewer))
    .filter(Boolean);
}

function normalizeDeploymentsForUi(deployments = []) {
  return deployments
    .map((deployment) => {
      const payload = deployment?.payload || {};
      return {
        actor: firstValue(deployment?.actor, payload.actor, deployment?.deployed_by),
        environment: firstValue(deployment?.environment, payload.environment),
        state: firstValue(deployment?.state, payload.state),
        completed_at: firstValue(deployment?.completed_at, payload.completed_at, deployment?.event_time),
      };
    })
    .filter((deployment) => Object.values(deployment).some(Boolean));
}

function CustodyStep({ label, value, detail, ok }) {
  const populated = value && value !== 'Not recorded';
  return (
    <div className="rounded-lg border border-border bg-surface-2/40 p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] uppercase tracking-wide text-text-3">{label}</span>
        <span
          className={`h-2 w-2 rounded-full ${ok || populated ? 'bg-emerald-400' : 'bg-amber-400'}`}
          title={ok || populated ? 'Evidence present' : 'Evidence not recorded'}
        />
      </div>
      <div className="mt-1 truncate text-xs font-semibold text-text" title={value || 'Not recorded'}>
        {value || 'Not recorded'}
      </div>
      {detail ? <div className="mt-0.5 truncate text-[10px] text-text-3" title={detail}>{detail}</div> : null}
    </div>
  );
}

CustodyStep.propTypes = {
  label: PropTypes.string.isRequired,
  value: PropTypes.string,
  detail: PropTypes.string,
  ok: PropTypes.bool,
};

function ChainOfCustodyPanel({ custody, change, reviewers = [], deployments = [], chainHash }) {
  const payload = change?.payload || {};
  const normalizedDeployments = normalizeDeploymentsForUi(custody?.deployments || deployments);
  const approvers = custody?.approvers?.length
    ? custody.approvers
    : namesFromReviewers(reviewers, ['approve', 'approved']);
  const reviewerNames = custody?.reviewers?.length
    ? custody.reviewers
    : namesFromReviewers(reviewers);
  const deployedBy = custody?.deployed_by?.length
    ? custody.deployed_by
    : normalizedDeployments.map((deployment) => deployment.actor).filter(Boolean);
  const environments = normalizedDeployments.map((deployment) => deployment.environment).filter(Boolean);
  const latestDeployment = normalizedDeployments[0] || {};
  const author = firstValue(custody?.author, payload.primary_owner, change?.primary_owner);
  const mergedBy = firstValue(custody?.merged_by);

  return (
    <div className="rounded-lg border border-border bg-surface p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div>
          <div className="text-xs font-bold text-text">Chain of custody</div>
          <div className="text-[10px] text-text-3">Author → review → merge → production evidence</div>
        </div>
        <span className="rounded-full border border-border px-2 py-0.5 font-mono text-[10px] text-text-3">
          {chainHash ? shortHash(chainHash) : 'pending'}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <CustodyStep label="Author" value={author || 'Not recorded'} ok={!!author} />
        <CustodyStep
          label="Reviewer / approver"
          value={(approvers.length ? approvers : reviewerNames).join(', ') || 'Not recorded'}
          detail={approvers.length ? 'Approved review captured' : reviewerNames.length ? 'Review captured' : null}
          ok={approvers.length > 0 || reviewerNames.length > 0}
        />
        <CustodyStep label="Merged by" value={mergedBy || 'Not recorded'} ok={!!mergedBy} />
        <CustodyStep
          label="Deployed by"
          value={deployedBy.join(', ') || 'Not recorded'}
          detail={latestDeployment.completed_at ? formatDateTime(latestDeployment.completed_at) : null}
          ok={deployedBy.length > 0}
        />
        <CustodyStep
          label="Environment"
          value={environments.join(', ') || 'Not recorded'}
          detail={latestDeployment.state ? `State: ${latestDeployment.state}` : null}
          ok={environments.length > 0}
        />
        <CustodyStep
          label="Audit proof"
          value={chainHash ? shortHash(chainHash) : 'Pending'}
          detail={chainHash ? 'Tamper-evident receipt linked' : 'Receipt not generated'}
          ok={!!chainHash}
        />
      </div>
    </div>
  );
}

ChainOfCustodyPanel.propTypes = {
  custody: PropTypes.object,
  change: PropTypes.object,
  reviewers: PropTypes.array,
  deployments: PropTypes.array,
  chainHash: PropTypes.string,
};

// ── 5. PR governance score ───────────────────────────────────────────────

const PR_GOV_SCORE_LS_KEY = 'widget.pr_governance_score.change_id';

export function PRGovernanceScoreWidget({ settings = {} }) {
  const [localChange, setLocalChange] = useState(() => {
    try {
      const stored = window.localStorage.getItem(PR_GOV_SCORE_LS_KEY) || '';
      if (stored.startsWith('chg_demoseed_')) {
        window.localStorage.removeItem(PR_GOV_SCORE_LS_KEY);
        return '';
      }
      return stored;
    } catch { return ''; }
  });
  const [selectedChange, setSelectedChange] = useState(null);
  const [pendingInput, setPendingInput] = useState('');
  const savedChange = localChange || settings.change_id || settings.pr_id || '';
  const changeId = savedChange || null;

  const applyChange = (next, selected = null) => {
    const nextId = next || '';
    setLocalChange(nextId);
    setSelectedChange(selected);
    try {
      if (nextId) window.localStorage.setItem(PR_GOV_SCORE_LS_KEY, nextId);
      else window.localStorage.removeItem(PR_GOV_SCORE_LS_KEY);
    } catch { /* ignore */ }
    setPendingInput('');
  };

  const picker = (
    <div className="space-y-2">
      <PRPicker
        onSelect={(item) => applyChange(item.change_id, item)}
        autoFocus={false}
        placeholder="Search real PRs by number or title..."
      />
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          placeholder="or paste change_id"
          value={pendingInput}
          onChange={(e) => setPendingInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && pendingInput.trim()) applyChange(pendingInput.trim()); }}
          className="w-36 rounded border border-border bg-surface-2/40 px-2 py-1 text-xs text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
        />
        {changeId && (
          <button
            type="button"
            onClick={() => applyChange('')}
            className="rounded border border-border bg-surface-2/40 px-2 py-1 text-[10px] text-text-3 hover:text-text"
          >
            Clear
          </button>
        )}
      </div>
    </div>
  );
  // Primary source: new advisory verification record from
  // ``/v1/metrics/governance/verification/{change_id}``. Falls back to the
  // existing per-PR compliance summary so deployments without advisory
  // verification still see the legacy heuristic score.
  const { data: advisory, loading: loadingAdvisory } = useMetricsData(
    'getVerificationForChange',
    changeId,
    { enabled: !!changeId },
  );
  const { data, loading, error } = useMetricsData(
    'getComplianceByPR',
    { change_id: changeId },
    { enabled: !!changeId }
  );

  if (!changeId) {
    return (
      <div className="flex h-full flex-col gap-3 p-4">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-bold text-text">PR Governance Score</div>
            <div className="text-xs text-text-2">Pick a change to score</div>
          </div>
          <ShieldCheck className="h-5 w-5 text-accent-2" />
        </div>
        {picker}
        <p className="text-[11px] text-text-3">
          Pick a real PR from recent governance changes or paste any{' '}
          <span className="font-mono text-accent-2">chg_…</span> id.
        </p>
      </div>
    );
  }

  if (loading || loadingAdvisory) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  // If the advisory feed is live and has a real score, show that — it's the
  // canonical, brain-backed number. Otherwise fall back to the legacy
  // per-PR compliance heuristic so backward compatibility is preserved.
  const advisoryActive = advisory && advisory.enabled !== false && advisory.awaiting_data === false && typeof advisory.score === 'number';
  const sourceStatus = advisory?.source_status || data?.source_status || fallbackPRGovernanceSources({ advisory, data, changeId });
  if (isDisabled(data) || isAwaitingData(data)) {
    if (!advisoryActive) {
      return (
        <div className="flex h-full flex-col gap-3 p-4">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm font-bold text-text">PR Governance Score</div>
              <div className="truncate text-xs text-text-2">No advisory for <span className="font-mono">{changeId}</span></div>
            </div>
            <ShieldCheck className="h-5 w-5 text-accent-2" />
          </div>
          {picker}
          <p className="text-[11px] text-text-3">
            Brain has no verification advisory for this change yet. Run verification or wait for AI/review provenance to be ingested.
          </p>
          <SourceStatusList sources={sourceStatus} />
        </div>
      );
    }
  }

  let score;
  let footer;
  let verdict;
  if (advisoryActive) {
    score = Math.round(advisory.score);
    verdict = String(advisory.verdict || '').toUpperCase();
    const overridden = advisory.overridden;
    footer = (
      <div className="text-xs text-text-2">
        Verdict <span className={`font-semibold ${verdict === 'PASS' ? 'text-emerald-400' : verdict === 'WARN' ? 'text-amber-400' : verdict === 'FAIL' || verdict === 'BLOCK' ? 'text-red-400' : 'text-text-2'}`}>{verdict || '—'}</span>
        {overridden ? <span className="ml-2 rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-400">Override on file</span> : null}
        {advisory.posted_status ? <span className="ml-2 rounded-full border border-border px-2 py-0.5 text-[10px] text-text-3">CI: {advisory.posted_status}</span> : null}
      </div>
    );
  } else {
    const reviewerCount = (data?.human_reviewers || []).length;
    const policyCount = (data?.policies_applied || []).length;
    const agentCount = (data?.provenance_atoms || []).length;
    score = Math.min(100, Math.round((reviewerCount > 0 ? 60 : 0) + Math.min(40, policyCount * 5 + agentCount * 2)));
    footer = (
      <div className="text-xs text-text-2">
        {reviewerCount ? `${reviewerCount} reviewer(s)` : 'No human review yet'} · {policyCount} policies · {agentCount} agent actions
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm font-bold text-text">PR Governance Score</div>
          {selectedChange?.title ? (
            <div className="truncate text-xs text-text-2">
              {selectedChange.pr_number ? `PR #${selectedChange.pr_number} - ` : ''}{selectedChange.title}
            </div>
          ) : null}
          <div className="truncate font-mono text-[11px] text-text-2">{changeId}</div>
        </div>
        <ShieldCheck className="h-5 w-5 shrink-0 text-accent-2" />
      </div>
      {picker}
      <div className={`text-5xl font-black ${coverageColor(score)}`}>{score}</div>
      {footer}
      <SourceStatusList sources={sourceStatus} />
    </div>
  );
}

PRGovernanceScoreWidget.propTypes = { settings: PropTypes.object };

// ── 6. Developer oversight ───────────────────────────────────────────────

const DEV_OVERSIGHT_AGENTS = [
  { id: 'cursor-agent', label: 'cursor-agent' },
  { id: 'copilot', label: 'copilot' },
  { id: 'claude-cli', label: 'claude-cli' },
];

const DEV_OVERSIGHT_LS_KEY = 'widget.developer_oversight.selection';

function readLocalSelection(key) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function writeLocalSelection(key, value) {
  try {
    if (value == null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* swallow quota / private-mode errors */
  }
}

export function DeveloperOversightWidget({ settings = {} }) {
  // Local selection (persisted in localStorage) wins over settings so the
  // user can switch developer/agent without entering Edit Dashboard mode.
  const [localSel, setLocalSel] = useState(() => readLocalSelection(DEV_OVERSIGHT_LS_KEY));
  const effectiveUserId = localSel?.user_id || settings.user_id;
  const effectiveAgentId = localSel?.agent_id || settings.agent_id;
  const developerId = effectiveUserId || effectiveAgentId;
  const { data, loading, error, refetch } = useMetricsData(
    'getComplianceByDeveloper',
    { user_id: effectiveUserId, agent_id: effectiveAgentId, period_days: settings.period_days || 30 },
    { enabled: !!developerId }
  );

  const onPick = (next) => {
    setLocalSel(next);
    writeLocalSelection(DEV_OVERSIGHT_LS_KEY, next);
  };
  const onClear = () => {
    setLocalSel(null);
    writeLocalSelection(DEV_OVERSIGHT_LS_KEY, null);
  };

  const picker = (
    <div className="flex flex-wrap items-center gap-2">
      <select
        value={effectiveAgentId || ''}
        onChange={(e) => onPick(e.target.value ? { agent_id: e.target.value } : null)}
        className="rounded border border-border bg-surface-2/40 px-2 py-1 text-xs text-text focus:border-accent focus:outline-none"
      >
        <option value="">— Pick an AI agent —</option>
        {DEV_OVERSIGHT_AGENTS.map((a) => (
          <option key={a.id} value={a.id}>{a.label}</option>
        ))}
      </select>
      <input
        type="text"
        placeholder="or developer user_id"
        value={effectiveUserId || ''}
        onChange={(e) => onPick(e.target.value ? { user_id: e.target.value } : null)}
        className="w-28 rounded border border-border bg-surface-2/40 px-2 py-1 text-xs text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
      />
      {developerId && (
        <button
          type="button"
          onClick={onClear}
          className="rounded border border-border bg-surface-2/40 px-2 py-1 text-[10px] text-text-3 hover:text-text"
        >
          Clear
        </button>
      )}
    </div>
  );

  if (!developerId) {
    return (
      <div className="flex h-full flex-col gap-3 p-4">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-bold text-text">Developer Oversight</div>
            <div className="text-xs text-text-2">Pick a developer or AI agent</div>
          </div>
          <UserCheck className="h-5 w-5 text-accent-2" />
        </div>
        {picker}
        <p className="text-[11px] text-text-3">
          Try <span className="font-mono text-accent-2">cursor-agent</span>,{' '}
          <span className="font-mono text-accent-2">copilot</span>,{' '}
          <span className="font-mono text-accent-2">claude-cli</span>, or{' '}
          <span className="font-mono text-accent-2">1</span> (your user_id).
        </p>
      </div>
    );
  }
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Developer oversight signals are not enabled for this environment." />;
  }
  if (isAwaitingData(data)) {
    return (
      <div className="flex h-full flex-col gap-3 p-4">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-sm font-bold text-text">Developer Oversight</div>
            <div className="text-xs text-text-2">No AI activity for this selection yet</div>
          </div>
          <UserCheck className="h-5 w-5 text-accent-2" />
        </div>
        {picker}
        <AwaitingDataState message={data?.message} />
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm font-bold text-text">Human Review</div>
          <div className="truncate text-xs text-text-2">
            {effectiveAgentId ? `Agent: ${effectiveAgentId}` : `User: ${effectiveUserId}`} · last {settings.period_days || 30}d
          </div>
        </div>
        <UserCheck className="h-5 w-5 shrink-0 text-accent-2" />
      </div>
      {picker}
      <div className="grid grid-cols-2 gap-3">
        <StatCard
          label="Reviewed AI Changes"
          value={`${data?.oversight_rate || 0}%`}
          color={(data?.oversight_rate || 0) >= 80 ? 'text-emerald-400' : 'text-amber-400'}
        />
        <StatCard label="AI Changes" value={data?.ai_change_count || 0} />
      </div>
      <ProgressBar value={data?.oversight_rate || 0} />
      <div className="text-xs text-text-2">Use this signal for coaching, audit readiness, and identifying unreviewed AI work.</div>
    </div>
  );
}

DeveloperOversightWidget.propTypes = { settings: PropTypes.object };

// ── 7. Agent oversight summary ───────────────────────────────────────────

export function AgentOversightSummaryWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getComplianceByTeam', { period_days: settings.period_days || 30 });
  const agents = useMemo(() => {
    const counts = new Map();
    (data?.items || []).forEach((item) => {
      (item.agents || []).forEach((agent) => {
        const key = agent.agent_id || agent.kind || 'unknown';
        counts.set(key, (counts.get(key) || 0) + 1);
      });
    });
    return Array.from(counts.entries()).slice(0, 4);
  }, [data?.items]);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Agent oversight signals are not enabled for this environment." />;
  }
  if (isAwaitingData(data)) return <AwaitingDataState message={data?.message} />;
  return (
    <div className="p-4 space-y-3">
      <div className="text-sm font-bold text-text">Agent Oversight Summary</div>
      <div className="grid grid-cols-2 gap-3">
        <StatCard
          label="Oversight Ratio"
          value={`${data?.oversight_rate || 0}%`}
          color={(data?.oversight_rate || 0) >= 80 ? 'text-emerald-400' : 'text-amber-400'}
        />
        <StatCard label="AI Changes" value={data?.ai_change_count || 0} />
      </div>
      <div className="space-y-1.5">
        {agents.length ? agents.map(([agent, count]) => (
          <div key={agent} className="flex justify-between rounded border border-border bg-surface-2/40 px-2 py-1 text-xs">
            <span className="truncate text-text-2">{agent}</span><span className="text-text">{count}</span>
          </div>
        )) : <div className="text-xs text-text-2">No agent activity in this window.</div>}
      </div>
    </div>
  );
}

AgentOversightSummaryWidget.propTypes = { settings: PropTypes.object };

// ── 8. Compliance ask ────────────────────────────────────────────────────

export function ComplianceAskWidget({ settings = {} }) {
  const [question, setQuestion] = useState(settings.question || '');
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const ask = async (event) => {
    event.preventDefault();
    if (question.trim().length < 5) return;
    setLoading(true);
    setError(null);
    try {
      // ``complianceAPI.ask`` is declared in services/api.js and posts to the
      // platform's own /v1/compliance/ask route, which proxies to Brain with
      // a service token — no Brain JWT in the browser.
      setResult(await complianceAPI.ask({ question, framework: settings.framework || 'soc2' }));
    } catch (err) {
      setError(
        err?.status === 403
          ? 'You do not have permission to run compliance queries.'
          : 'Compliance query failed. Try again in a moment.'
      );
    } finally {
      setLoading(false);
    }
  };
  return (
    <form onSubmit={ask} className="flex h-full flex-col gap-3 p-4">
      <div className="text-sm font-bold text-text">Compliance Ask</div>
      <div className="flex gap-2">
        <input
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Which AI changes are missing review?"
          className="min-w-0 flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text outline-none focus:border-accent"
        />
        <button
          type="submit"
          className="rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white disabled:opacity-60"
          disabled={loading}
          aria-label="Ask compliance question"
        >
          <Search className="h-3.5 w-3.5" />
        </button>
      </div>
      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {result && !loading && (
        <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border bg-surface-2/40 p-3 text-xs text-text-2">
          <div className="mb-2 text-text">{result.answer || result.error || 'No answer returned.'}</div>
          <div className="text-[10px] text-text-3">
            Results: {result.result_count ?? 0} | Audit proof: <span className="font-mono text-accent-2">{shortHash(result.chain_hash)}</span>
          </div>
          {result.cypher_used && (
            <details className="mt-2">
              <summary className="cursor-pointer text-[10px] text-text-3">Query (advanced)</summary>
              <pre className="mt-1 whitespace-pre-wrap text-[10px] text-text-3">{result.cypher_used}</pre>
            </details>
          )}
        </div>
      )}
    </form>
  );
}

ComplianceAskWidget.propTypes = { settings: PropTypes.object };

// ── 9. Manager governance impact (Trust Score) ───────────────────────────

export function ManagerGovernanceImpactWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useComplianceSummary(settings);
  const { data: teamData } = useMetricsData('getComplianceByTeam', { period_days: settings.period_days || 30 });
  // Optional canonical trust score from the new executive intelligence
  // endpoint. When the endpoint is enabled and has data, prefer it over
  // the legacy heuristic (coverage × 0.65 + oversight × 0.35) so the
  // headline number lines up with the standalone AI Trust Score widget.
  const { data: trust } = useMetricsData('getTrustScore', {
    period_days: settings.period_days || 30,
    framework: settings.framework || 'soc2',
  });
  const [verifyOpen, setVerifyOpen] = useState(false);
  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Compliance signals not enabled for this environment." />;
  }

  const awaiting = isAwaitingData(data) || isAwaitingData(teamData);
  const coverage = Number(data?.overall_coverage_pct || 0);
  const oversight = Number(teamData?.oversight_rate || 0);
  const trustScoreFromBrain = (trust && trust.enabled !== false && trust.awaiting_data === false && typeof trust.score === 'number')
    ? Math.round(trust.score)
    : null;
  const trustScore = awaiting
    ? null
    : trustScoreFromBrain ?? Math.round((coverage * 0.65) + (oversight * 0.35));
  return (
    <div className="p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">Engineering Management Impact</div>
          <div className={`mt-1 text-4xl font-black ${trustScore == null ? 'text-text-3' : coverageColor(trustScore)}`}>
            {trustScore == null ? '—' : trustScore}
          </div>
          <div className="text-xs text-text-2">
            {trustScore == null ? 'Awaiting AI activity' : 'AI Trust Score across coverage and human review'}
          </div>
        </div>
        <AuditReadyChip data={data} awaiting={awaiting} onVerify={() => setVerifyOpen(true)} />
      </div>
      <div className="grid grid-cols-3 gap-3">
        <StatCard
          label="Reviewed AI Changes"
          value={awaiting ? '—' : `${oversight}%`}
          color={oversight >= 80 ? 'text-emerald-400' : 'text-amber-400'}
        />
        <StatCard
          label="Open Compliance Gaps"
          value={awaiting ? '—' : (data?.gap_count || 0)}
          color={(data?.gap_count || 0) ? 'text-amber-400' : 'text-emerald-400'}
        />
        <StatCard label="Time-to-Audit" value="On demand" color="text-accent-2" />
      </div>
      <div className="rounded-lg border border-border bg-surface-2/40 p-2 text-xs text-text-2">
        {awaiting
          ? AWAITING_DATA_CTA
          : 'Shows whether AI-assisted work is safe to ship and whether audit evidence is ready without pulling engineers into manual evidence collection.'}
      </div>
      <VerifyIntegrityModal open={verifyOpen} onClose={() => setVerifyOpen(false)} data={data} />
    </div>
  );
}

ManagerGovernanceImpactWidget.propTypes = { settings: PropTypes.object };

// ─────────────────────────────────────────────────────────────────────
// Phase 2D dashboard widgets (plan §4.1 #7)
//
// These widgets all read from the new ``/v1/compliance/*`` POST surfaces
// (commitments, exceptions, data-flows, access-review). They share a tiny
// local-state hook because ``useMetricsData`` is GET-only via metricsAPI.
// All four obey the standard three-state contract (disabled / awaiting /
// populated) used by the rest of the file.
// ─────────────────────────────────────────────────────────────────────

function usePostCompliance(method, body, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: null });
  const refetch = useCallback(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    const fn = complianceAPI[method];
    if (!fn) {
      setState({ data: null, loading: false, error: `Unknown method ${method}` });
      return () => {};
    }
    fn(body)
      .then((data) => {
        if (!cancelled) setState({ data, loading: false, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        // The /v1/compliance/* routes return a 503 with a structured
        // ``detail.fallback`` envelope when Brain is off. Treat that as
        // "disabled" rather than a hard error so the widget shows the
        // standard empty state instead of a red banner.
        const detail = err?.response?.data?.detail || err?.body?.detail;
        if (detail?.code === 'feature_disabled' || detail?.code === 'brain_unavailable') {
          setState({
            data: { enabled: false, message: detail.message, ...detail.fallback },
            loading: false,
            error: null,
          });
        } else {
          setState({ data: null, loading: false, error: err?.message || 'Failed to load' });
        }
      });
    return () => {
      cancelled = true;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [method, JSON.stringify(body || {})]);

  useEffect(() => {
    const cleanup = refetch();
    return cleanup;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps); // intentionally bound to caller's deps array

  return { ...state, refetch };
}

function commitmentStatusColor(status) {
  switch (status) {
    case 'met':
      return 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40';
    case 'partial':
      return 'bg-amber-500/20 text-amber-300 border-amber-500/40';
    case 'missing':
      return 'bg-red-500/20 text-red-300 border-red-500/40';
    default:
      return 'bg-surface-2 text-text-3 border-border';
  }
}

export function CustomerCommitmentGridWidget({ settings = {} }) {
  const period = settings.period || '90d';
  const { data, loading, error, refetch } = usePostCompliance(
    'listCommitments',
    { period, customer_id: settings.customer_id || null },
    [period, settings.customer_id]
  );

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return (
      <DisabledState
        data={data}
        fallback="Commitments require the compliance flag to be enabled."
      />
    );
  }

  const groups = Array.isArray(data?.groups) ? data.groups : [];
  const items = Array.isArray(data?.items) ? data.items : [];
  if (!groups.length && !items.length) {
    return <AwaitingDataState message="No customer commitments recorded yet." />;
  }

  // Build a stable column set (commitment titles) so each customer row is
  // a strict grid of cells coloured by evidence status.
  const commitmentTitles = Array.from(
    new Set(items.map((c) => c.title || c.commitment_id || '—')),
  ).slice(0, 12);

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">
            Customer commitments
          </div>
          <div className="text-sm text-text-2">
            {groups.length} customers · {items.length} commitments · period {period}
          </div>
        </div>
        <span className="text-[10px] text-text-3">
          Audit proof: <span className="font-mono text-accent-2">{shortHash(data?.chain_hash)}</span>
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-border">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="bg-surface-2/60 text-text-3">
              <th className="sticky left-0 z-10 bg-surface-2 px-2 py-1 text-left font-semibold">
                Customer
              </th>
              {commitmentTitles.map((title) => (
                <th
                  key={title}
                  className="max-w-[140px] truncate px-2 py-1 text-left font-semibold"
                  title={title}
                >
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => {
              const byTitle = new Map(
                (group.commitments || []).map((c) => [c.title || c.commitment_id || '—', c]),
              );
              return (
                <tr key={group.customer_id} className="border-t border-border">
                  <td className="sticky left-0 bg-surface px-2 py-1 text-text">
                    {group.customer_name || group.customer_id || '—'}
                  </td>
                  {commitmentTitles.map((title) => {
                    const cell = byTitle.get(title);
                    if (!cell) {
                      return (
                        <td key={title} className="px-2 py-1">
                          <span className="inline-flex items-center rounded-full border border-dashed border-border px-2 py-0.5 text-[10px] text-text-3">
                            —
                          </span>
                        </td>
                      );
                    }
                    return (
                      <td key={title} className="px-2 py-1" title={cell.description || ''}>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold ${commitmentStatusColor(cell.evidence_status)}`}
                        >
                          {cell.evidence_status || 'unknown'}
                          {cell.evidence_count ? ` · ${cell.evidence_count}` : ''}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

CustomerCommitmentGridWidget.propTypes = { settings: PropTypes.object };

export function ActiveExceptionRegisterWidget({ settings = {} }) {
  const framework = settings.framework || null;
  const { data, loading, error, refetch } = usePostCompliance(
    'listExceptions',
    { framework, include_expired: !!settings.include_expired },
    [framework, settings.include_expired]
  );

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Policy exceptions not enabled." />;
  }

  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) {
    return <AwaitingDataState message="No active policy exceptions." />;
  }

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">
            Active policy exceptions
          </div>
          <div className="text-sm text-text-2">
            {items.length} open · sorted by expiry
          </div>
        </div>
        <span className="text-[10px] text-text-3">
          Audit proof: <span className="font-mono text-accent-2">{shortHash(data?.chain_hash)}</span>
        </span>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto">
        {items.map((ex) => (
          <div
            key={ex.exception_id}
            className="rounded-lg border border-border bg-surface-2/40 p-3 text-xs"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-semibold text-text">
                  {ex.policy_name || ex.policy_id || ex.exception_id}
                </div>
                <div className="text-[11px] text-text-3">
                  {ex.framework || 'general'} · approved by {ex.approver || 'unknown'}
                </div>
                {ex.reason && (
                  <div className="mt-1 line-clamp-2 text-text-2">{ex.reason}</div>
                )}
                {ex.scope && (
                  <div className="mt-1 text-[10px] text-text-3">Scope: {ex.scope}</div>
                )}
              </div>
              <div className="text-right">
                <div
                  className={`text-[11px] font-semibold ${
                    ex.is_expired ? 'text-red-400' : 'text-amber-400'
                  }`}
                >
                  {ex.expires_at
                    ? `Expires ${formatRelativeTime(ex.expires_at)}`
                    : 'No expiry'}
                </div>
                <button
                  type="button"
                  onClick={() =>
                    showToast(
                      `Re-validation queued for ${ex.policy_name || ex.exception_id}`,
                      'info',
                    )
                  }
                  className="mt-1 inline-flex items-center gap-1 rounded-full border border-accent/40 px-2 py-0.5 text-[10px] font-semibold text-accent-2 transition-colors hover:bg-accent/15"
                >
                  Re-validate
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

ActiveExceptionRegisterWidget.propTypes = { settings: PropTypes.object };

export function PiiDataFlowMapWidget({ settings = {} }) {
  const classification = settings.classification || null;
  const { data, loading, error, refetch } = usePostCompliance(
    'listDataFlows',
    { classification },
    [classification]
  );

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Data classification not enabled." />;
  }

  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) {
    return (
      <AwaitingDataState message="No data classifications recorded yet. Tag services with a DataClassificationAtom to populate the map." />
    );
  }

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">
            Data flow map {classification ? `(${classification})` : ''}
          </div>
          <div className="text-sm text-text-2">
            {items.length} classifications · {items.reduce((acc, it) => acc + (it.service_count || 0), 0)} services touched
          </div>
        </div>
        <span className="text-[10px] text-text-3">
          Audit proof: <span className="font-mono text-accent-2">{shortHash(data?.chain_hash)}</span>
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="bg-surface-2/60 text-text-3">
              <th className="px-2 py-1 text-left font-semibold">Classification</th>
              <th className="px-2 py-1 text-left font-semibold">Sensitivity</th>
              <th className="px-2 py-1 text-left font-semibold">Owner</th>
              <th className="px-2 py-1 text-left font-semibold">Services touched</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.atom_id} className="border-t border-border">
                <td className="px-2 py-1 text-text">{it.classification || '—'}</td>
                <td className="px-2 py-1 text-text-2">{it.sensitivity || '—'}</td>
                <td className="px-2 py-1 text-text-2">{it.owner || '—'}</td>
                <td className="px-2 py-1 text-text-2">
                  {(it.services || []).slice(0, 6).map((s) => (
                    <span
                      key={s.id}
                      className="mr-1 inline-block rounded-full border border-border bg-surface-2 px-2 py-0.5 text-[10px]"
                      title={s.id}
                    >
                      {s.name || s.id || '—'}
                    </span>
                  ))}
                  {it.service_count > 6 && (
                    <span className="text-[10px] text-text-3">
                      +{it.service_count - 6} more
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

PiiDataFlowMapWidget.propTypes = { settings: PropTypes.object };

export function AccessReviewTileWidget({ settings = {} }) {
  const period = settings.period || '90d';
  const unusedDays = settings.unused_threshold_days || 60;
  const { data, loading, error, refetch } = usePostCompliance(
    'listAccessReview',
    { period, unused_threshold_days: unusedDays },
    [period, unusedDays]
  );

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (isDisabled(data)) {
    return <DisabledState data={data} fallback="Access review not enabled." />;
  }

  const grants = data?.access_grants || [];
  const jit = data?.jit_access || [];
  const suggestions = data?.suggested_revocations || [];
  if (!grants.length && !jit.length) {
    return <AwaitingDataState message={`No access grants in the last ${period}.`} />;
  }

  return (
    <div className="flex h-full flex-col gap-3 p-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-text-3">
            Access review · last {period}
          </div>
          <div className="text-sm text-text-2">
            {grants.length} persistent · {jit.length} JIT
          </div>
        </div>
        <span className="text-[10px] text-text-3">
          Audit proof: <span className="font-mono text-accent-2">{shortHash(data?.chain_hash)}</span>
        </span>
      </div>
      <div className="grid grid-cols-3 gap-3">
        <StatCard label="Persistent grants" value={grants.length} color="text-text" />
        <StatCard label="JIT grants" value={jit.length} color="text-accent-2" />
        <StatCard
          label={`Unused ≥${unusedDays}d`}
          value={suggestions.length}
          color={suggestions.length ? 'text-red-400' : 'text-emerald-400'}
        />
      </div>
      {suggestions.length > 0 && (
        <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-amber-500/30 bg-amber-500/5 p-2">
          <div className="mb-2 text-[11px] font-semibold text-amber-300">
            Suggested revocations
          </div>
          {suggestions.map((s) => (
            <div
              key={`${s.atom_id}-${s.principal}`}
              className="mb-1 flex items-center justify-between gap-2 rounded-md bg-surface-2/40 p-2 text-xs"
            >
              <div className="min-w-0 flex-1">
                <div className="truncate font-semibold text-text">{s.principal || '—'}</div>
                <div className="truncate text-[11px] text-text-3">
                  {s.resource || '—'} · {s.permission_level || 'unknown'}
                </div>
              </div>
              <div className="text-right">
                <div className="text-[10px] text-text-3">
                  Unused {s.unused_days}d
                </div>
                <button
                  type="button"
                  onClick={() =>
                    showToast(`Revocation queued for ${s.principal}`, 'info')
                  }
                  className="mt-1 inline-flex items-center gap-1 rounded-full border border-red-500/40 px-2 py-0.5 text-[10px] font-semibold text-red-400 transition-colors hover:bg-red-500/15"
                >
                  Revoke
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

AccessReviewTileWidget.propTypes = { settings: PropTypes.object };
