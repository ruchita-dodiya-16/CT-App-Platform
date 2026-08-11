/**
 * WidgetInfoPopover — enterprise-grade widget information popover.
 *
 * Shows structured info for a widget: summary, benefits, key metrics,
 * best-for, and data source. Triggered by the (i) icon in WidgetCard
 * or inline in the WidgetManager catalog.
 *
 * Closes on click-outside or Escape key.
 */

import React, { useEffect, useRef } from 'react';
import PropTypes from 'prop-types';
import { X, CheckCircle, BarChart2, Users, Database } from 'lucide-react';

export default function WidgetInfoPopover({ info, title, onClose, inline = false }) {
  const ref = useRef(null);

  useEffect(() => {
    function handleKey(e) {
      if (e.key === 'Escape') onClose();
    }
    function handleClickOutside(e) {
      if (!inline && ref.current && !ref.current.contains(e.target)) onClose();
    }
    document.addEventListener('keydown', handleKey);
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('keydown', handleKey);
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [onClose, inline]);

  if (!info) return null;

  const content = (
    <div className="space-y-3">
      {/* Summary */}
      {info.summary && (
        <p className="text-xs leading-relaxed text-text-2">{info.summary}</p>
      )}

      {/* Benefits */}
      {info.benefits?.length > 0 && (
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-text-3">
            <CheckCircle className="h-3 w-3" />
            Why this matters
          </div>
          <ul className="space-y-1">
            {info.benefits.map((b, i) => (
              <li key={i} className="flex items-start gap-1.5 text-xs text-text-2">
                <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                {b}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Key metrics */}
      {info.key_metrics?.length > 0 && (
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-text-3">
            <BarChart2 className="h-3 w-3" />
            Key metrics
          </div>
          <div className="flex flex-wrap gap-1.5">
            {info.key_metrics.map((m, i) => (
              <span
                key={i}
                className="rounded-full border border-border bg-surface-2 px-2 py-0.5 text-[10px] text-text-2"
              >
                {m}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Footer: best for + data source */}
      <div className="border-t border-border pt-2 space-y-1">
        {info.best_for && (
          <div className="flex items-start gap-1.5 text-[10px] text-text-3">
            <Users className="mt-0.5 h-3 w-3 shrink-0" />
            <span>
              <strong className="text-text-2">Best for:</strong> {info.best_for}
            </span>
          </div>
        )}
        {info.data_source && (
          <div className="flex items-start gap-1.5 text-[10px] text-text-3">
            <Database className="mt-0.5 h-3 w-3 shrink-0" />
            <span>
              <strong className="text-text-2">Source:</strong> {info.data_source}
            </span>
          </div>
        )}
      </div>
    </div>
  );

  if (inline) {
    return (
      <div className="mt-2 rounded-lg border border-border bg-surface p-3">
        {content}
      </div>
    );
  }

  return (
    <div
      ref={ref}
      className="w-72 rounded-xl border border-border bg-surface shadow-2xl"
    >
      {/* Popover header */}
      <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
        <span className="text-xs font-semibold text-text">{title}</span>
        <button
          onClick={onClose}
          className="rounded p-0.5 text-text-3 hover:text-text transition-colors"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="p-3">{content}</div>
    </div>
  );
}

WidgetInfoPopover.propTypes = {
  info: PropTypes.shape({
    summary: PropTypes.string,
    benefits: PropTypes.arrayOf(PropTypes.string),
    key_metrics: PropTypes.arrayOf(PropTypes.string),
    best_for: PropTypes.string,
    data_source: PropTypes.string,
  }),
  title: PropTypes.string,
  onClose: PropTypes.func.isRequired,
  inline: PropTypes.bool,
};
