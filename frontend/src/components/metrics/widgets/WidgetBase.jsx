/**
 * WidgetBase — shared wrapper for all metric widget components.
 *
 * Exports:
 * - WidgetSkeleton    — loading state
 * - WidgetEmpty       — empty/no-data state
 * - WidgetError       — error state with optional retry button
 * - WidgetConfigPrompt— configuration-required state
 * - WidgetErrorBoundary — class component that catches render errors
 * - StatCard          — single stat tile with optional trend arrow
 */

import React from 'react';
import PropTypes from 'prop-types';

export function WidgetSkeleton() {
  return (
    <div className="animate-pulse space-y-3 p-4">
      <div className="h-4 rounded bg-surface-2 w-1/2" />
      <div className="h-8 rounded bg-surface-2 w-3/4" />
      <div className="h-4 rounded bg-surface-2 w-full" />
      <div className="h-4 rounded bg-surface-2 w-5/6" />
    </div>
  );
}

export function WidgetEmpty({ message = 'No data available' }) {
  return (
    <div className="flex flex-col items-center justify-center h-full p-6 text-center text-text-2">
      <svg className="w-8 h-8 mb-2 opacity-40" fill="none" viewBox="0 0 24 24" stroke="currentColor">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414A1 1 0 0120 9.414V19a2 2 0 01-2 2z" />
      </svg>
      <p className="text-sm">{message}</p>
    </div>
  );
}

/**
 * WidgetConfigPrompt — shown when a widget requires entity configuration
 * (user_id, group_id, pr_number) before it can display data.
 */
export function WidgetConfigPrompt({ field, label, hint }) {
  return (
    <div className="flex flex-col items-center justify-center h-full p-6 text-center gap-2">
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-accent/10">
        <svg className="w-5 h-5 text-accent-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M10.343 3.94c.09-.542.56-.94 1.11-.94h1.093c.55 0 1.02.398 1.11.94l.149.894c.07.424.384.764.78.93.398.164.855.142 1.205-.108l.737-.527a1.125 1.125 0 011.45.12l.773.774c.39.389.44 1.002.12 1.45l-.527.737c-.25.35-.272.806-.107 1.204.165.397.505.71.93.78l.893.15c.543.09.94.56.94 1.109v1.094c0 .55-.397 1.02-.94 1.11l-.893.149c-.425.07-.765.383-.93.78-.165.398-.143.854.107 1.204l.527.738c.32.447.269 1.06-.12 1.45l-.774.773a1.125 1.125 0 01-1.449.12l-.738-.527c-.35-.25-.806-.272-1.203-.107-.397.165-.71.505-.781.929l-.149.894c-.09.542-.56.94-1.11.94h-1.094c-.55 0-1.019-.398-1.11-.94l-.148-.894c-.071-.424-.384-.764-.781-.93-.398-.164-.854-.142-1.204.108l-.738.527c-.447.32-1.06.269-1.45-.12l-.773-.774a1.125 1.125 0 01-.12-1.45l.527-.737c.25-.35.273-.806.108-1.204-.165-.397-.505-.71-.93-.78l-.894-.15c-.542-.09-.94-.56-.94-1.109v-1.094c0-.55.398-1.02.94-1.11l.894-.149c.424-.07.765-.383.93-.78.165-.398.143-.854-.108-1.204l-.526-.738a1.125 1.125 0 01.12-1.45l.773-.773a1.125 1.125 0 011.45-.12l.737.527c.35.25.807.272 1.204.107.397-.165.71-.505.78-.929l.15-.894z" />
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
        </svg>
      </div>
      <p className="text-sm font-semibold text-text">{label || 'Configuration required'}</p>
      {hint && <p className="text-xs text-text-3 max-w-[180px] leading-snug">{hint}</p>}
      <p className="text-[10px] text-text-3 mt-1">Click the ⚙ icon in the widget header to configure</p>
    </div>
  );
}

export function WidgetError({ message, onRetry }) {
  const text = !message
    ? 'Failed to load widget data'
    : typeof message === 'string'
      ? message
      : (message?.message || message?.detail || 'Widget error');

  return (
    <div className="flex flex-col items-center justify-center gap-2 p-4 text-center">
      <div className="flex items-center gap-2 text-sm text-red-400">
        <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
        <span className="text-left">{text}</span>
      </div>
      {onRetry && (
        <button
          onClick={onRetry}
          className="text-[11px] px-2 py-1 rounded border border-red-400/30 text-red-400 hover:bg-red-400/10 transition-colors"
        >
          Retry
        </button>
      )}
    </div>
  );
}

/**
 * WidgetErrorBoundary — catches render-time JS errors in child widgets
 * so one crashing widget never takes down the entire grid.
 */
export class WidgetErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
    this.handleReset = this.handleReset.bind(this);
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, info) {

    console.error('[WidgetErrorBoundary]', error, info?.componentStack);
  }

  handleReset() {
    this.setState({ hasError: false, error: null });
  }

  render() {
    if (this.state.hasError) {
      return (
        <WidgetError
          message={this.state.error?.message || 'Widget crashed unexpectedly'}
          onRetry={this.handleReset}
        />
      );
    }
    return this.props.children;
  }
}

export function StatCard({ label, value, sub, trend, color = 'text-text' }) {
  const trendColor = trend > 0 ? 'text-emerald' : trend < 0 ? 'text-red-400' : 'text-text-2';
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-text-2">{label}</span>
      <span className={`text-2xl font-bold ${color}`}>{value}</span>
      {(sub || trend !== undefined) && (
        <span className={`text-xs ${trendColor}`}>
          {trend !== undefined && (trend > 0 ? '↑ ' : trend < 0 ? '↓ ' : '→ ')}
          {sub}
        </span>
      )}
    </div>
  );
}

StatCard.propTypes = {
  label: PropTypes.string.isRequired,
  value: PropTypes.oneOfType([PropTypes.string, PropTypes.number]).isRequired,
  sub: PropTypes.string,
  trend: PropTypes.number,
  color: PropTypes.string,
};

WidgetEmpty.propTypes = { message: PropTypes.string };
WidgetError.propTypes = {
  message: PropTypes.oneOfType([PropTypes.string, PropTypes.object]),
  onRetry: PropTypes.func,
};
WidgetErrorBoundary.propTypes = { children: PropTypes.node };
WidgetConfigPrompt.propTypes = { field: PropTypes.string, label: PropTypes.string, hint: PropTypes.string };
