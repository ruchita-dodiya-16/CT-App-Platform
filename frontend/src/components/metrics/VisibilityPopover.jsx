/**
 * VisibilityPopover — role and member visibility control for widgets and groups.
 *
 * Three modes:
 * - "all": visible to everyone with page access
 * - "roles": restricted to specific org roles
 * - "specific": specific roles + specific members by ID
 *
 * Default: { mode: "all" }
 */

import React, { useState, useEffect, useRef } from 'react';
import PropTypes from 'prop-types';
import { X, Eye, EyeOff, Check } from 'lucide-react';

const ORG_ROLES = [
  { value: 'owner', label: 'Owner' },
  { value: 'admin', label: 'Admin' },
  { value: 'manager', label: 'Manager' },
  { value: 'developer', label: 'Developer' },
  { value: 'viewer', label: 'Viewer' },
];

const MODES = [
  { value: 'all', label: 'Visible to all', description: 'Anyone with dashboard access can see this' },
  { value: 'roles', label: 'Restrict by role', description: 'Only members with selected roles can see this' },
  { value: 'specific', label: 'Specific members', description: 'Only selected roles + specific members' },
];

export default function VisibilityPopover({ visibility, onSave, onClose, label = 'Item' }) {
  const ref = useRef(null);
  const initial = visibility || { mode: 'all', roles: [], member_ids: [] };
  const [mode, setMode] = useState(initial.mode || 'all');
  const [roles, setRoles] = useState(initial.roles || []);
  const [memberIdsRaw, setMemberIdsRaw] = useState((initial.member_ids || []).join(', '));

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [onClose]);

  function toggleRole(role) {
    setRoles((prev) =>
      prev.includes(role) ? prev.filter((r) => r !== role) : [...prev, role]
    );
  }

  function handleSave() {
    const member_ids = memberIdsRaw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .map(Number)
      .filter((n) => !isNaN(n));

    onSave({ mode, roles, member_ids });
    onClose();
  }

  return (
    <div
      ref={ref}
      className="absolute right-0 top-6 z-50 w-64 rounded-xl border border-border bg-surface shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
        <span className="text-xs font-semibold text-text">Visibility — {label}</span>
        <button onClick={onClose} className="rounded p-0.5 text-text-3 hover:text-text">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="space-y-3 p-3">
        {/* Mode selector */}
        <div className="space-y-1.5">
          {MODES.map((m) => (
            <button
              key={m.value}
              onClick={() => setMode(m.value)}
              className={`flex w-full items-start gap-2 rounded-md border px-2.5 py-2 text-left text-xs transition-colors ${
                mode === m.value
                  ? 'border-accent bg-accent/10 text-accent-2'
                  : 'border-border text-text-2 hover:border-border-hover'
              }`}
            >
              <div className="mt-0.5 shrink-0">
                {mode === m.value ? (
                  <Eye className="h-3.5 w-3.5" />
                ) : (
                  <EyeOff className="h-3.5 w-3.5 opacity-40" />
                )}
              </div>
              <div>
                <div className="font-semibold">{m.label}</div>
                <div className="mt-0.5 text-[10px] leading-snug text-text-3">{m.description}</div>
              </div>
            </button>
          ))}
        </div>

        {/* Role checkboxes — shown when mode is roles or specific */}
        {(mode === 'roles' || mode === 'specific') && (
          <div>
            <label className="mb-1.5 block text-[10px] font-semibold uppercase tracking-wide text-text-3">
              Allowed roles
            </label>
            <div className="space-y-1">
              {ORG_ROLES.map((r) => (
                <label key={r.value} className="flex cursor-pointer items-center gap-2">
                  <div
                    onClick={() => toggleRole(r.value)}
                    className={`flex h-4 w-4 items-center justify-center rounded border transition-colors ${
                      roles.includes(r.value)
                        ? 'border-accent bg-accent'
                        : 'border-border bg-bg hover:border-accent/50'
                    }`}
                  >
                    {roles.includes(r.value) && <Check className="h-2.5 w-2.5 text-white" />}
                  </div>
                  <span className="text-xs text-text-2">{r.label}</span>
                </label>
              ))}
            </div>
          </div>
        )}

        {/* Member IDs — shown only in specific mode */}
        {mode === 'specific' && (
          <div>
            <label className="mb-1.5 block text-[10px] font-semibold uppercase tracking-wide text-text-3">
              Member IDs (comma-separated)
            </label>
            <input
              type="text"
              value={memberIdsRaw}
              onChange={(e) => setMemberIdsRaw(e.target.value)}
              placeholder="e.g., 12, 45, 88"
              className="w-full rounded-md border border-border bg-bg px-2 py-1.5 text-xs text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
            />
          </div>
        )}

        <div className="flex justify-end gap-2 border-t border-border pt-2">
          <button
            onClick={onClose}
            className="rounded px-2 py-1 text-[10px] text-text-2 hover:text-text"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            className="rounded bg-accent px-2.5 py-1 text-[10px] font-semibold text-white hover:bg-accent/90"
          >
            Save
          </button>
        </div>
      </div>
    </div>
  );
}

VisibilityPopover.propTypes = {
  visibility: PropTypes.shape({
    mode: PropTypes.string,
    roles: PropTypes.arrayOf(PropTypes.string),
    member_ids: PropTypes.arrayOf(PropTypes.number),
  }),
  onSave: PropTypes.func.isRequired,
  onClose: PropTypes.func.isRequired,
  label: PropTypes.string,
};
