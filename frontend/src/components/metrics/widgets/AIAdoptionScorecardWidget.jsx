/**
 * AIAdoptionScorecardWidget
 *
 * Computes an A–F letter grade from 4 weighted sub-scores derived from
 * existing /engineering and /waste-report data. Inspired by:
 * - Cortex Scorecards (goal-setting + measurement loop)
 * - Swarmia benchmarks ("great / good / attention" labeling)
 * - DX Core 4 framework (outcome-focused grading)
 *
 * Sub-scores:
 *   Adoption breadth  (30%) — agent_contribution_pct
 *   Code quality      (25%) — AI defect rate vs manual delta
 *   Efficiency        (25%) — ide_acceptance_rate
 *   Waste control     (20%) — 1 - (waste / spend)
 *
 * Shows:
 * - Large letter grade with traffic-light color
 * - 4 horizontal sub-score bars
 * - Actionable one-line recommendation (lowest sub-score wins focus)
 * - Industry benchmark labels per Swarmia style
 */

import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';

// ── Scoring helpers ───────────────────────────────────────────────────────────

function scoreAdoption(pct) {
  if (pct >= 60) return 1.0;
  if (pct >= 40) return 0.8;
  if (pct >= 20) return 0.55;
  if (pct >= 10) return 0.3;
  return 0.1;
}

function scoreQuality(defect) {
  // defect = { ai: { defect_rate }, manual: { defect_rate } }
  const aiRate = defect?.ai?.defect_rate ?? 0;
  const manualRate = defect?.manual?.defect_rate ?? 0;
  if (manualRate === 0) return aiRate === 0 ? 0.8 : 0.5;
  const delta = manualRate - aiRate; // positive = AI is better
  if (delta > 0.05) return 1.0;
  if (delta > 0.02) return 0.8;
  if (delta >= 0) return 0.6;
  if (delta > -0.02) return 0.4;
  return 0.2;
}

function scoreEfficiency(acceptance) {
  const rate = (acceptance || 0) * 100;
  if (rate >= 70) return 1.0;
  if (rate >= 55) return 0.8;
  if (rate >= 40) return 0.55;
  if (rate >= 25) return 0.3;
  return 0.15;
}

function scoreWasteControl(totalSpend, totalWaste) {
  if (!totalSpend || totalSpend === 0) return 0.7; // no data, neutral
  const ratio = totalWaste / totalSpend;
  if (ratio <= 0.05) return 1.0;
  if (ratio <= 0.15) return 0.8;
  if (ratio <= 0.25) return 0.6;
  if (ratio <= 0.40) return 0.4;
  return 0.2;
}

function scoreToGrade(score) {
  if (score >= 0.9) return 'A';
  if (score >= 0.75) return 'B';
  if (score >= 0.58) return 'C';
  if (score >= 0.4) return 'D';
  return 'F';
}

function benchmarkLabel(score) {
  if (score >= 0.85) return 'Great';
  if (score >= 0.65) return 'Good';
  if (score >= 0.45) return 'Attention';
  return 'Needs work';
}

const GRADE_STYLES = {
  A: { text: 'text-emerald-400', bg: 'bg-emerald-500/10', border: 'border-emerald-500/30' },
  B: { text: 'text-teal-400',   bg: 'bg-teal-500/10',    border: 'border-teal-500/30' },
  C: { text: 'text-amber-400',  bg: 'bg-amber-500/10',   border: 'border-amber-500/30' },
  D: { text: 'text-orange-400', bg: 'bg-orange-500/10',  border: 'border-orange-500/30' },
  F: { text: 'text-red-400',    bg: 'bg-red-500/10',     border: 'border-red-500/30' },
};

const BENCH_STYLES = {
  Great:        'text-emerald-400',
  Good:         'text-teal-400',
  Attention:    'text-amber-400',
  'Needs work': 'text-red-400',
};

// ── Sub-score bar ─────────────────────────────────────────────────────────────

function SubScoreBar({ label, score, weight }) {
  const pct = Math.round(score * 100);
  const bench = benchmarkLabel(score);
  const barColor = score >= 0.85 ? 'bg-emerald-500'
    : score >= 0.65 ? 'bg-teal-500'
    : score >= 0.45 ? 'bg-amber-500'
    : 'bg-red-500';

  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-center justify-between text-[10px]">
        <span className="text-text-2">{label}</span>
        <div className="flex items-center gap-1.5">
          <span className={`font-semibold ${BENCH_STYLES[bench]}`}>{bench}</span>
          <span className="text-text-3">{pct}%</span>
          <span className="text-text-3 opacity-60">w:{weight}%</span>
        </div>
      </div>
      <div className="h-1.5 w-full rounded-full bg-surface-2 overflow-hidden">
        <div
          className={`h-full rounded-full transition-all duration-500 ${barColor}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

// ── Recommendation ────────────────────────────────────────────────────────────

function getRecommendation(subScores) {
  const sorted = [...subScores].sort((a, b) => a.score - b.score);
  const worst = sorted[0];
  const recs = {
    'Adoption': 'AI adoption is low — run an enablement session and share usage guides with your team.',
    'Code Quality': 'AI-generated code has a higher revert rate than manual — review prompt patterns and add more tests.',
    'Efficiency': 'Low acceptance rate — developers are rejecting AI suggestions frequently. Consider prompt quality training.',
    'Waste Control': 'High waste detected — retry storms or abandoned sessions are costing money. Review the Waste Report.',
  };
  return recs[worst.label] || 'Review sub-scores above to identify the highest-impact area for improvement.';
}

// ── Main widget ───────────────────────────────────────────────────────────────

export default function AIAdoptionScorecardWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  const { data: engData, loading: engLoading, error: engError } = useMetricsData('getEngineering', { period_days: periodDays });
  const { data: wasteData, loading: wasteLoading } = useMetricsData('getWasteReport', { period_days: periodDays });

  const loading = engLoading || wasteLoading;

  if (loading) return <WidgetSkeleton />;
  if (engError) return <WidgetError message={engError} />;
  if (!engData) return <WidgetEmpty message="No data available. Connect your VCS and IDE extension to start tracking." />;

  const impact = engData.impact || {};
  const acceptance = engData.acceptance || {};
  const defect = engData.defect_rate || {};
  const spend = engData.spend || {};
  const totalWaste = wasteData?.total_estimated_waste_usd || 0;
  const totalSpend = spend.total_cost_usd || 0;

  const s1 = scoreAdoption(impact.agent_contribution_pct || 0);
  const s2 = scoreQuality(defect);
  const s3 = scoreEfficiency(acceptance.ide_acceptance_rate || 0);
  const s4 = scoreWasteControl(totalSpend, totalWaste);

  const subScores = [
    { label: 'Adoption',      score: s1, weight: 30 },
    { label: 'Code Quality',  score: s2, weight: 25 },
    { label: 'Efficiency',    score: s3, weight: 25 },
    { label: 'Waste Control', score: s4, weight: 20 },
  ];

  const overall = s1 * 0.30 + s2 * 0.25 + s3 * 0.25 + s4 * 0.20;
  const grade = scoreToGrade(overall);
  const gStyle = GRADE_STYLES[grade];
  const recommendation = getRecommendation(subScores);

  return (
    <div className="p-4 space-y-4">
      {/* Grade + headline */}
      <div className="flex items-center gap-4">
        <div className={`flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl border-2 ${gStyle.bg} ${gStyle.border}`}>
          <span className={`text-4xl font-black ${gStyle.text}`}>{grade}</span>
        </div>
        <div className="min-w-0">
          <div className="text-sm font-bold text-text">AI Adoption Score</div>
          <div className="text-xs text-text-2 mt-0.5">
            Overall: <span className={`font-semibold ${gStyle.text}`}>{Math.round(overall * 100)}/100</span>
            {' · '}<span className={gStyle.text}>{benchmarkLabel(overall)}</span>
          </div>
          <div className="text-[10px] text-text-3 mt-1">
            Weighted from 4 adoption, quality, and efficiency signals
          </div>
        </div>
      </div>

      {/* Sub-score bars */}
      <div className="space-y-2.5">
        {subScores.map((s) => (
          <SubScoreBar key={s.label} label={s.label} score={s.score} weight={s.weight} />
        ))}
      </div>

      {/* Recommendation */}
      <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 px-3 py-2">
        <div className="text-[10px] font-semibold uppercase tracking-wide text-amber-400 mb-1">Focus Area</div>
        <p className="text-xs text-text-2 leading-snug">{recommendation}</p>
      </div>
    </div>
  );
}
