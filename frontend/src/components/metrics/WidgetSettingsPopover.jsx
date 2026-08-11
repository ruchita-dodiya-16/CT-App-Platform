/**
 * WidgetSettingsPopover — settings gear popover for a widget.
 *
 * Shows relevant settings fields based on widget type.
 * Uses EntitySearchSelect for developer and team fields — no IDs needed.
 */

import React, { useState, useEffect, useRef } from 'react';
import PropTypes from 'prop-types';
import { X, Save } from 'lucide-react';
import EntitySearchSelect from './EntitySearchSelect';

// Fields that use EntitySearchSelect instead of raw text input
const ENTITY_FIELDS = {
  user_id: 'developer',
  group_id: 'team',
};

const WIDGET_SETTINGS_SCHEMA = {
  developer_spotlight: [
    { key: 'user_id', label: 'Focus on developer (optional)', entityType: 'developer', required: false },
    { key: 'period_days', label: 'Period (days)', type: 'number', placeholder: '30', required: false },
  ],
  team_summary: [
    { key: 'group_id', label: 'Focus on team (optional)', entityType: 'team', required: false },
    { key: 'period_days', label: 'Period (days)', type: 'number', placeholder: '30', required: false },
  ],
  pr_lineage_chain: [
    { key: 'pr_number', label: 'Default PR Number (optional)', type: 'number', placeholder: 'e.g., 42', required: false },
  ],
  pr_governance_score: [
    {
      key: 'change_id',
      label: 'Change to score',
      type: 'text',
      placeholder: 'e.g., select from recent PRs or paste chg_...',
      required: false,
    },
  ],
  spend_breakdown: [
    {
      key: 'groupBy',
      label: 'Group by',
      type: 'select',
      options: [
        { value: 'model', label: 'Model' },
        { value: 'team', label: 'Team' },
        { value: 'user', label: 'User' },
      ],
    },
  ],
  waste_pattern_card: [
    {
      key: 'pattern',
      label: 'Pattern to highlight',
      type: 'select',
      options: [
        { value: '', label: 'Auto (most costly)' },
        { value: 'abandoned_sessions', label: 'Abandoned Sessions' },
        { value: 'retry_storms', label: 'Retry Storms' },
        { value: 'model_overkill', label: 'Model Overkill' },
        { value: 'unused_generations', label: 'Unused Generations' },
      ],
    },
  ],
};

export default function WidgetSettingsPopover({ widget, onSave, onClose }) {
  const ref = useRef(null);
  const schema = WIDGET_SETTINGS_SCHEMA[widget.type] || [];
  const [values, setValues] = useState({ ...widget.settings });

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [onClose]);

  function handleSubmit(e) {
    e.preventDefault();
    const saved = { ...values };
    schema.forEach((field) => {
      if (field.type === 'number' && saved[field.key] !== undefined && saved[field.key] !== '') {
        saved[field.key] = Number(saved[field.key]);
      }
    });
    // Remove empty/null optional values
    Object.keys(saved).forEach((k) => {
      if (saved[k] === '' || saved[k] === null || saved[k] === undefined) delete saved[k];
    });
    onSave(saved);
  }

  return (
    <div
      ref={ref}
      className="w-72 rounded-xl border border-border bg-surface shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
        <span className="text-xs font-semibold text-text">Widget Settings</span>
        <button onClick={onClose} className="rounded p-0.5 text-text-3 hover:text-text">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3 p-3">
        {schema.length === 0 ? (
          <p className="text-xs text-text-3">No configurable settings for this widget.</p>
        ) : (
          schema.map((field) => (
            <div key={field.key}>
              <label className="mb-1.5 block text-[10px] font-semibold uppercase tracking-wide text-text-3">
                {field.label}
                {field.required && <span className="ml-0.5 text-red-400">*</span>}
              </label>

              {field.entityType === 'developer' ? (
                <EntitySearchSelect
                  type="developer"
                  value={values[field.key] || null}
                  onSelect={(dev) => setValues((v) => ({ ...v, [field.key]: dev ? dev.user_id : undefined }))}
                  placeholder="All developers (leaderboard)"
                />
              ) : field.entityType === 'team' ? (
                <EntitySearchSelect
                  type="team"
                  value={values[field.key] || null}
                  onSelect={(team) => setValues((v) => ({ ...v, [field.key]: team ? team.id : undefined }))}
                  placeholder="All teams (org-wide)"
                />
              ) : field.type === 'select' ? (
                <select
                  value={values[field.key] ?? ''}
                  onChange={(e) => setValues((v) => ({ ...v, [field.key]: e.target.value }))}
                  className="w-full rounded-md border border-border bg-bg px-2 py-1.5 text-xs text-text focus:border-accent focus:outline-none"
                >
                  {field.options?.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              ) : (
                <input
                  type={field.type || 'text'}
                  value={values[field.key] ?? ''}
                  placeholder={field.placeholder}
                  onChange={(e) => setValues((v) => ({ ...v, [field.key]: e.target.value }))}
                  className="w-full rounded-md border border-border bg-bg px-2 py-1.5 text-xs text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
                />
              )}

              {field.entityType && (
                <p className="mt-1 text-[10px] text-text-3">
                  Leave blank to show {field.entityType === 'developer' ? 'all developers' : 'all teams'} automatically.
                </p>
              )}
            </div>
          ))
        )}

        <div className="flex justify-end gap-2 border-t border-border pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded px-2 py-1 text-[10px] text-text-2 hover:text-text"
          >
            Cancel
          </button>
          <button
            type="submit"
            className="flex items-center gap-1 rounded bg-accent px-2.5 py-1 text-[10px] font-semibold text-white hover:bg-accent/90"
          >
            <Save className="h-2.5 w-2.5" />
            Save
          </button>
        </div>
      </form>
    </div>
  );
}

WidgetSettingsPopover.propTypes = {
  widget: PropTypes.object.isRequired,
  onSave: PropTypes.func.isRequired,
  onClose: PropTypes.func.isRequired,
};
