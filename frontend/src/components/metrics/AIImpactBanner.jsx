/**
 * AIImpactBanner — persistent KPI header cards above the widget grid.
 *
 * Features:
 * - View-aware: different default cards for Engineering / Management / Security / Executive
 * - Customizable: click "Customize" to pick which cards to show (min 2, max 6)
 * - Info bubbles: each card has an (i) icon with an explanation popover
 * - Traffic-light status indicators + trend badges
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import ReactDOM from 'react-dom';
import PropTypes from 'prop-types';
import { useMetricsData } from '../../hooks/useMetricsData';
import {
  TrendingUp,
  TrendingDown,
  Minus,
  Zap,
  Clock,
  Shield,
  Leaf,
  Info,
  X,
  DollarSign,
  Bug,
  GitPullRequest,
  BarChart2,
  Activity,
  CheckCircle,
  Users,
} from 'lucide-react';

// ── All possible header KPI cards ────────────────────────────────────────────

const HEADER_CARD_REGISTRY = {
  ai_adoption: {
    id: 'ai_adoption',
    label: 'AI Adoption Rate',
    icon: Zap,
    iconColor: 'text-violet-400',
    category: 'productivity',
    info: 'Percentage of PRs this period that used AI coding tools. Measures how broadly your team is leveraging AI assistance across the software delivery lifecycle.',
    getValue: (eng) => {
      const pct = eng?.impact?.agent_contribution_pct;
      return { raw: pct, display: pct != null ? fmtPct(pct) : '—' };
    },
    getStatus: (eng) => {
      const pct = eng?.impact?.agent_contribution_pct;
      if (pct == null) return 'unknown';
      if (pct >= 50) return 'great';
      if (pct >= 25) return 'good';
      if (pct >= 10) return 'attention';
      return 'low';
    },
    getSubtitle: (eng) => {
      const pct = eng?.impact?.agent_contribution_pct;
      return pct != null
        ? `${fmtPct(pct)} of your PRs this period used AI coding tools`
        : 'Connect your VCS to measure adoption';
    },
  },
  time_saved: {
    id: 'time_saved',
    label: 'Est. Time Saved',
    icon: Clock,
    iconColor: 'text-emerald-400',
    category: 'productivity',
    info: 'Estimated developer hours recaptured through AI coding assistance. Computed by multiplying AI-attributed lines by average coding speed ratios. When hourly rate is configured, shows dollar value.',
    getValue: (eng) => {
      const h = eng?.impact?.estimated_hours_saved;
      return { raw: h, display: h != null ? fmtHours(h) : '—' };
    },
    getStatus: (eng) => {
      const h = eng?.impact?.estimated_hours_saved;
      if (h == null) return 'unknown';
      return h > 0 ? 'good' : 'unknown';
    },
    getSubtitle: (eng) => {
      const impact = eng?.impact || {};
      if (impact.estimated_hours_saved == null) return 'Set hourly rate in Settings for cost estimate';
      return impact.developer_hourly_rate_usd
        ? `~$${(impact.estimated_cost_saved_usd || 0).toLocaleString('en-US', { maximumFractionDigits: 0 })} in developer cost recaptured`
        : `~${fmtHours(impact.estimated_hours_saved)} of developer capacity freed up`;
    },
  },
  code_durability: {
    id: 'code_durability',
    label: 'Code Durability',
    icon: Leaf,
    iconColor: 'text-teal-400',
    category: 'quality',
    info: 'Percentage of AI-generated code still present in the codebase after 30 days. High durability means AI is producing lasting, production-worthy code rather than throwaway snippets.',
    getValue: (eng) => {
      const rate = eng?.acceptance?.code_survival_30d_rate;
      const pct = rate != null ? rate * 100 : null;
      return { raw: pct, display: pct != null ? fmtPct(pct) : '—' };
    },
    getStatus: (eng) => {
      const rate = eng?.acceptance?.code_survival_30d_rate;
      if (rate == null) return 'unknown';
      const pct = rate * 100;
      if (pct >= 80) return 'great';
      if (pct >= 60) return 'good';
      if (pct >= 40) return 'attention';
      return 'low';
    },
    getSubtitle: (eng) => {
      const rate = eng?.acceptance?.code_survival_30d_rate;
      return rate != null
        ? `${fmtPct(rate * 100)} of AI-generated code is still in production after 30 days`
        : 'Install the IDE extension to track code survival';
    },
  },
  waste_efficiency: {
    id: 'waste_efficiency',
    label: 'Waste Efficiency',
    icon: Shield,
    iconColor: 'text-amber-400',
    category: 'cost',
    info: 'Percentage of AI spend that produced lasting, non-wasted value. Computed as (total spend - detected waste) / total spend. Higher is better — low scores indicate recoverable waste.',
    getValue: (eng, waste) => {
      const totalSpend = eng?.spend?.total_cost_usd || 0;
      const wasteTotal = waste?.total_estimated_waste_usd || 0;
      const pct = totalSpend > 0 ? ((totalSpend - wasteTotal) / totalSpend) * 100 : null;
      return { raw: pct, display: pct != null ? fmtPct(pct) : '—' };
    },
    getStatus: (eng, waste) => {
      const totalSpend = eng?.spend?.total_cost_usd || 0;
      const wasteTotal = waste?.total_estimated_waste_usd || 0;
      const pct = totalSpend > 0 ? ((totalSpend - wasteTotal) / totalSpend) * 100 : null;
      if (pct == null) return 'unknown';
      if (pct >= 90) return 'great';
      if (pct >= 75) return 'good';
      if (pct >= 60) return 'attention';
      return 'low';
    },
    getSubtitle: (eng, waste) => {
      const totalSpend = eng?.spend?.total_cost_usd || 0;
      const wasteTotal = waste?.total_estimated_waste_usd || 0;
      if (totalSpend <= 0) return 'No spend data for this period';
      return wasteTotal > 0
        ? `$${wasteTotal.toFixed(2)} in recoverable waste detected this period`
        : 'No waste patterns detected — efficient usage';
    },
  },
  total_spend: {
    id: 'total_spend',
    label: 'Total AI Spend',
    icon: DollarSign,
    iconColor: 'text-green-400',
    category: 'cost',
    info: 'Total cost of AI coding tool usage across all models and team members for this period. Includes both input and output token costs.',
    getValue: (eng) => {
      const v = eng?.spend?.total_cost_usd;
      return { raw: v, display: v != null ? `$${v.toFixed(2)}` : '—' };
    },
    getStatus: (eng) => (eng?.spend?.total_cost_usd != null ? 'good' : 'unknown'),
    getSubtitle: (eng) => {
      const v = eng?.spend?.total_cost_usd;
      return v != null ? `Across all models and team members` : 'Connect AI providers to track spend';
    },
  },
  defect_rate: {
    id: 'defect_rate',
    label: 'AI Defect Rate',
    icon: Bug,
    iconColor: 'text-red-400',
    category: 'quality',
    info: 'Revert rate for AI-assisted PRs compared to manually written PRs. Lower is better. A key quality signal for determining if AI code is production-safe.',
    getValue: (eng) => {
      const rate = (eng?.defect_rate?.ai?.defect_rate || 0) * 100;
      return { raw: rate, display: fmtPct(rate, 2) };
    },
    getStatus: (eng) => {
      const aiRate = (eng?.defect_rate?.ai?.defect_rate || 0) * 100;
      const humanRate = (eng?.defect_rate?.manual?.defect_rate || 0) * 100;
      if (!eng?.defect_rate) return 'unknown';
      if (aiRate <= humanRate && aiRate < 5) return 'great';
      if (aiRate <= humanRate) return 'good';
      if (aiRate < humanRate * 1.5) return 'attention';
      return 'low';
    },
    getSubtitle: (eng) => {
      const aiRate = (eng?.defect_rate?.ai?.defect_rate || 0) * 100;
      const humanRate = (eng?.defect_rate?.manual?.defect_rate || 0) * 100;
      if (!eng?.defect_rate) return 'No revert data available';
      const delta = Math.abs(aiRate - humanRate).toFixed(2);
      return aiRate <= humanRate
        ? `${delta}pp lower than manual code`
        : `${delta}pp higher than manual code`;
    },
  },
  acceptance_rate: {
    id: 'acceptance_rate',
    label: 'Acceptance Rate',
    icon: CheckCircle,
    iconColor: 'text-blue-400',
    category: 'productivity',
    info: 'Percentage of AI-generated code suggestions that developers accept. High acceptance means AI is generating useful, relevant code. Declining rates may indicate model or prompt quality issues.',
    getValue: (eng) => {
      const rate = (eng?.acceptance?.ide_acceptance_rate || 0) * 100;
      return { raw: rate, display: fmtPct(rate) };
    },
    getStatus: (eng) => {
      if (!eng?.acceptance) return 'unknown';
      const rate = (eng.acceptance.ide_acceptance_rate || 0) * 100;
      if (rate >= 70) return 'great';
      if (rate >= 50) return 'good';
      if (rate >= 30) return 'attention';
      return 'low';
    },
    getSubtitle: (eng) => {
      if (!eng?.acceptance) return 'Install IDE extension to track acceptance';
      return 'of AI code suggestions accepted by developers';
    },
  },
  lead_time: {
    id: 'lead_time',
    label: 'Avg Lead Time',
    icon: GitPullRequest,
    iconColor: 'text-indigo-400',
    category: 'delivery',
    info: 'Average time from first AI trace to production deployment. Measures the full pipeline speed for AI-assisted features. Shorter lead times indicate faster delivery.',
    getValue: (eng) => {
      const h = eng?.lead_time?.avg_lead_time_hours || 0;
      return { raw: h, display: h > 0 ? fmtHours(h) : '—' };
    },
    getStatus: (eng) => {
      const h = eng?.lead_time?.avg_lead_time_hours;
      if (!h) return 'unknown';
      if (h < 24) return 'great';
      if (h < 72) return 'good';
      if (h < 168) return 'attention';
      return 'low';
    },
    getSubtitle: (eng) => {
      const h = eng?.lead_time?.avg_lead_time_hours;
      if (!h) return 'No deployments recorded this period';
      return `Features reach production in ~${(h / 24).toFixed(1)} days`;
    },
  },
  total_prs: {
    id: 'total_prs',
    label: 'PRs Analyzed',
    icon: BarChart2,
    iconColor: 'text-purple-400',
    category: 'delivery',
    info: 'Total number of pull requests analyzed this period, split by AI-assisted vs manual. Provides context for all other metrics.',
    getValue: (eng) => {
      const ai = eng?.impact?.prs_ai_assisted || 0;
      const manual = eng?.impact?.prs_manual || 0;
      return { raw: ai + manual, display: String(ai + manual) };
    },
    getStatus: (eng) => {
      const total = (eng?.impact?.prs_ai_assisted || 0) + (eng?.impact?.prs_manual || 0);
      if (total === 0) return 'unknown';
      return total >= 10 ? 'good' : 'attention';
    },
    getSubtitle: (eng) => {
      const ai = eng?.impact?.prs_ai_assisted || 0;
      const manual = eng?.impact?.prs_manual || 0;
      return `${ai} AI-assisted, ${manual} manual`;
    },
  },
  active_devs: {
    id: 'active_devs',
    label: 'Active Developers',
    icon: Users,
    iconColor: 'text-cyan-400',
    category: 'team',
    info: 'Number of developers who used AI coding tools during this period. Tracks adoption breadth across your team.',
    getValue: (eng) => {
      const v = eng?.task_usage?.active_developers || eng?.impact?.active_developers;
      return { raw: v, display: v != null ? String(v) : '—' };
    },
    getStatus: (eng) => {
      const v = eng?.task_usage?.active_developers || eng?.impact?.active_developers;
      if (!v) return 'unknown';
      return v >= 3 ? 'good' : 'attention';
    },
    getSubtitle: () => 'Used AI coding tools this period',
  },
  ai_traces: {
    id: 'ai_traces',
    label: 'AI Interactions',
    icon: Activity,
    iconColor: 'text-orange-400',
    category: 'activity',
    info: 'Total number of AI coding interactions (prompts, completions, edits) recorded this period. Indicates overall AI activity volume.',
    getValue: (eng) => {
      const v = eng?.impact?.total_traces;
      return { raw: v, display: v != null ? v.toLocaleString() : '—' };
    },
    getStatus: (eng) => {
      const v = eng?.impact?.total_traces;
      if (!v) return 'unknown';
      return v >= 50 ? 'good' : 'attention';
    },
    getSubtitle: () => 'AI coding events recorded this period',
  },
};

// ── View-specific default card selections ─────────────────────────────────────

const VIEW_DEFAULT_CARDS = {
  engineering: ['ai_adoption', 'acceptance_rate', 'code_durability', 'defect_rate'],
  management: ['ai_adoption', 'time_saved', 'waste_efficiency', 'lead_time'],
  security: ['defect_rate', 'code_durability', 'waste_efficiency', 'ai_adoption'],
  executive: ['ai_adoption', 'time_saved', 'code_durability', 'waste_efficiency'],
};

const DEFAULT_CARDS = VIEW_DEFAULT_CARDS.engineering;

const LS_HEADER_CARDS_PREFIX = 'metrics_header_cards_';
const MIN_CARDS = 0;
const MAX_CARDS = 4;

// ── Helpers ──────────────────────────────────────────────────────────────────

const STATUS_STYLES = {
  great:     { dot: 'bg-emerald-500', text: 'text-emerald-400', label: 'GREAT' },
  good:      { dot: 'bg-blue-500',    text: 'text-blue-400',    label: 'GOOD' },
  attention: { dot: 'bg-amber-500',   text: 'text-amber-400',   label: 'NEEDS ATTENTION' },
  low:       { dot: 'bg-red-500',     text: 'text-red-400',     label: 'LOW' },
  unknown:   { dot: 'bg-surface-2',   text: 'text-text-3',      label: '—' },
};

function fmtHours(h) {
  if (!h || h === 0) return '0h';
  if (h < 1) return `${Math.round(h * 60)}m`;
  if (h < 24) return `${h.toFixed(1)}h`;
  return `${(h / 8).toFixed(1)} days`;
}

function fmtPct(v, decimals = 1) {
  if (v === null || v === undefined) return '—';
  return `${Number(v).toFixed(decimals)}%`;
}

// ── Info Popover ──────────────────────────────────────────────────────────────

function CardInfoPopover({ label, info, onClose, anchorRect }) {
  const ref = useRef(null);

  useEffect(() => {
    function handleKey(e) { if (e.key === 'Escape') onClose(); }
    function handleClick(e) {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    }
    document.addEventListener('keydown', handleKey);
    document.addEventListener('mousedown', handleClick);
    return () => {
      document.removeEventListener('keydown', handleKey);
      document.removeEventListener('mousedown', handleClick);
    };
  }, [onClose]);

  if (!anchorRect) return null;

  // Determine if we have enough space below; if not, flip above.
  // Use a conservative popover height estimate (240px) for the flip check.
  const POPOVER_H = 240;
  const spaceBelow = window.innerHeight - anchorRect.bottom - 8;
  const spaceAbove = anchorRect.top - 8;
  const openUp = spaceBelow < POPOVER_H && spaceAbove > spaceBelow;

  // Horizontal: keep within viewport with 8px margin on each side.
  const left = Math.max(8, Math.min(anchorRect.right - 260, window.innerWidth - 268));

  const style = {
    position: 'fixed',
    top: openUp ? undefined : anchorRect.bottom + 6,
    bottom: openUp ? (window.innerHeight - anchorRect.top + 6) : undefined,
    left,
    zIndex: 9999,
  };

  return ReactDOM.createPortal(
    <div ref={ref} style={style} className="w-64 rounded-xl border border-border bg-surface shadow-2xl">
      <div className="flex items-center justify-between border-b border-border px-3 py-2 shrink-0">
        <span className="text-xs font-semibold text-text">{label}</span>
        <button onClick={onClose} className="rounded p-0.5 text-text-3 hover:text-text transition-colors">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      {/* Scrollable content so long descriptions don't get cut off */}
      <div className="p-3 overflow-y-auto" style={{ maxHeight: Math.min(spaceBelow - 10, 220) }}>
        <p className="text-xs leading-relaxed text-text-2">{info}</p>
      </div>
    </div>,
    document.body
  );
}

// ── Trend Badge ──────────────────────────────────────────────────────────────

function TrendBadge({ current, previous, higherIsBetter = true }) {
  if (previous == null || previous === 0) return null;
  const delta = current - previous;
  const pctChange = Math.abs((delta / previous) * 100).toFixed(1);
  const isPositive = higherIsBetter ? delta > 0 : delta < 0;
  const isNeutral = Math.abs(delta) < 0.5;

  if (isNeutral) {
    return (
      <span className="flex items-center gap-0.5 text-[10px] text-text-3">
        <Minus className="h-3 w-3" /> No change
      </span>
    );
  }

  return (
    <span className={`flex items-center gap-0.5 text-[10px] ${isPositive ? 'text-emerald-400' : 'text-red-400'}`}>
      {isPositive ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
      {pctChange}% vs prior period
    </span>
  );
}

// ── Single KPI tile ──────────────────────────────────────────────────────────

function KPITile({ cardDef, engData, wasteData, loading }) {
  const [infoOpen, setInfoOpen] = useState(false);
  const [anchorRect, setAnchorRect] = useState(null);
  const infoBtnRef = useRef(null);

  const Icon = cardDef.icon;
  const val = cardDef.getValue(engData, wasteData);
  const statusKey = cardDef.getStatus(engData, wasteData);
  const subtitle = cardDef.getSubtitle(engData, wasteData);
  const st = STATUS_STYLES[statusKey] || STATUS_STYLES.unknown;

  const handleInfoClick = useCallback((e) => {
    e.stopPropagation();
    if (infoBtnRef.current) {
      setAnchorRect(infoBtnRef.current.getBoundingClientRect());
    }
    setInfoOpen((v) => !v);
  }, []);

  return (
    <div className="flex flex-1 min-w-0 items-start gap-3 rounded-xl border border-border bg-card px-4 py-3 relative group">
      <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface-2 ${cardDef.iconColor}`}>
        <Icon className="h-4 w-4" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 mb-0.5">
          <div className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
          <span className={`text-[10px] font-semibold uppercase tracking-wide ${st.text}`}>{st.label}</span>
        </div>
        {loading ? (
          <div className="h-7 w-20 rounded bg-surface-2 animate-pulse" />
        ) : (
          <div className="text-2xl font-bold text-text leading-tight">{val.display}</div>
        )}
        <div className="text-[11px] text-text-2 mt-0.5 leading-snug">{cardDef.label}</div>
        {!loading && subtitle && (
          <div className="text-[10px] text-text-3 mt-1 leading-snug italic">{subtitle}</div>
        )}
      </div>

      {/* Info icon */}
      <button
        ref={infoBtnRef}
        onClick={handleInfoClick}
        className="absolute top-2.5 right-2.5 p-0.5 rounded text-text-3 hover:text-accent-2 transition-colors opacity-0 group-hover:opacity-100"
        title={`About ${cardDef.label}`}
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {infoOpen && (
        <CardInfoPopover
          label={cardDef.label}
          info={cardDef.info}
          anchorRect={anchorRect}
          onClose={() => setInfoOpen(false)}
        />
      )}
    </div>
  );
}

// ── Customize Dialog ──────────────────────────────────────────────────────────

function CustomizeCardsDialog({ selectedIds, onSave, onClose, viewTemplateKey }) {
  const [selected, setSelected] = useState(new Set(selectedIds));
  const allCards = Object.values(HEADER_CARD_REGISTRY);

  const categories = [...new Set(allCards.map((c) => c.category))];

  function toggle(id) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        if (next.size >= MAX_CARDS) return prev;
        next.add(id);
      }
      return next;
    });
  }

  function handleResetDefaults() {
    const defaults = VIEW_DEFAULT_CARDS[viewTemplateKey] || DEFAULT_CARDS;
    setSelected(new Set(defaults));
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        className="w-full max-w-lg rounded-xl border border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-text">Customize Header Cards</h2>
            <p className="text-[11px] text-text-3 mt-0.5">
              Select up to {MAX_CARDS} cards. {selected.size} of {MAX_CARDS} selected.
            </p>
          </div>
          <button onClick={onClose} className="rounded p-1 text-text-3 hover:text-text">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="px-5 py-4 space-y-4 max-h-[60vh] overflow-y-auto">
          {categories.map((cat) => (
            <div key={cat}>
              <p className="text-[10px] font-semibold uppercase tracking-wide text-text-3 mb-2 capitalize">{cat}</p>
              <div className="grid grid-cols-2 gap-2">
                {allCards.filter((c) => c.category === cat).map((card) => {
                  const isSelected = selected.has(card.id);
                  const atMax = selected.size >= MAX_CARDS && !isSelected;
                  const atMin = false; // min is 0, always allow deselect
                  const CardIcon = card.icon;
                  return (
                    <button
                      key={card.id}
                      onClick={() => toggle(card.id)}
                      disabled={atMax || atMin}
                      className={`flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-left text-xs transition-colors ${
                        isSelected
                          ? 'border-accent bg-accent/10 text-accent-2'
                          : atMax
                          ? 'border-border opacity-40 cursor-not-allowed text-text-3'
                          : 'border-border text-text-2 hover:border-border-hover hover:text-text'
                      }`}
                    >
                      <div className={`flex h-6 w-6 shrink-0 items-center justify-center rounded ${card.iconColor} bg-surface-2`}>
                        <CardIcon className="h-3 w-3" />
                      </div>
                      <div className="min-w-0">
                        <div className="font-semibold truncate">{card.label}</div>
                        <div className="text-[10px] text-text-3 leading-snug mt-0.5 line-clamp-2">{card.info}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between border-t border-border px-5 py-3">
          <button
            onClick={handleResetDefaults}
            className="text-[11px] text-text-3 hover:text-text transition-colors"
          >
            Reset to view defaults
          </button>
          <div className="flex gap-2">
            <button
              onClick={onClose}
              className="rounded-md border border-border px-3 py-1.5 text-xs text-text-2 hover:text-text"
            >
              Cancel
            </button>
            <button
              onClick={() => { onSave([...selected]); onClose(); }}
              disabled={selected.size > MAX_CARDS}
              className="rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent/90 disabled:opacity-50"
            >
              Apply
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ── Main component ───────────────────────────────────────────────────────────

// AIImpactBanner accepts an optional `customizeOpen` + `onCustomizeClose` from
// the parent so the customize dialog can be triggered from the edit toolbar.
export default function AIImpactBanner({
  periodDays = 30,
  viewTemplateKey = 'engineering',
  customizeOpen: externalOpen = false,
  onCustomizeClose,
}) {
  const { data: engData, loading: engLoading } = useMetricsData('getEngineering', { period_days: periodDays });
  const { data: wasteData, loading: wasteLoading } = useMetricsData('getWasteReport', { period_days: periodDays });

  const loading = engLoading || wasteLoading;
  const storageKey = LS_HEADER_CARDS_PREFIX + (viewTemplateKey || 'default');

  const [selectedCardIds, setSelectedCardIds] = useState(() => {
    try {
      const stored = localStorage.getItem(LS_HEADER_CARDS_PREFIX + (viewTemplateKey || 'default'));
      if (stored) {
        const parsed = JSON.parse(stored);
        if (Array.isArray(parsed) && parsed.length <= MAX_CARDS) {
          const valid = parsed.filter((id) => HEADER_CARD_REGISTRY[id]);
          if (valid.length > 0) return valid;
        }
      }
    } catch { /* ignore */ }
    return VIEW_DEFAULT_CARDS[viewTemplateKey] || DEFAULT_CARDS;
  });

  useEffect(() => {
    const key = LS_HEADER_CARDS_PREFIX + (viewTemplateKey || 'default');
    try {
      const stored = localStorage.getItem(key);
      if (stored) {
        const parsed = JSON.parse(stored);
        if (Array.isArray(parsed) && parsed.length <= MAX_CARDS) {
          const valid = parsed.filter((id) => HEADER_CARD_REGISTRY[id]);
          if (valid.length > 0) { setSelectedCardIds(valid); return; }
        }
      }
    } catch { /* ignore */ }
    setSelectedCardIds(VIEW_DEFAULT_CARDS[viewTemplateKey] || DEFAULT_CARDS);
  }, [viewTemplateKey]);

  function handleSaveCards(ids) {
    setSelectedCardIds(ids);
    localStorage.setItem(storageKey, JSON.stringify(ids));
  }

  const cards = selectedCardIds.map((id) => HEADER_CARD_REGISTRY[id]).filter(Boolean);

  return (
    <div className="py-3">
      {cards.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {cards.map((cardDef) => (
            <KPITile
              key={cardDef.id}
              cardDef={cardDef}
              engData={engData}
              wasteData={wasteData}
              loading={loading}
            />
          ))}
        </div>
      )}

      {externalOpen && (
        <CustomizeCardsDialog
          selectedIds={selectedCardIds}
          viewTemplateKey={viewTemplateKey}
          onSave={handleSaveCards}
          onClose={() => onCustomizeClose?.()}
        />
      )}
    </div>
  );
}

AIImpactBanner.propTypes = {
  periodDays: PropTypes.number,
  viewTemplateKey: PropTypes.string,
  customizeOpen: PropTypes.bool,
  onCustomizeClose: PropTypes.func,
};
