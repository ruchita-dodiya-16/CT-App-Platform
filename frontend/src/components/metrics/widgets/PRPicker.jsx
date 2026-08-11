/**
 * PRPicker — Tailwind combobox for selecting a Change by PR # / title.
 *
 * Why: the legacy "set change_id or pr_id" placeholder was unusable for end
 * users — nobody knows the synthetic ULID atom IDs. The picker loads recent
 * changes from the platform proxy (``/v1/governance/changes/recent``) and
 * lets users filter live.
 *
 * Contract:
 *   <PRPicker onSelect={({change_id, title, pr_number}) => ...} />
 *
 * Empty / error states are handled with the existing widget primitives so
 * the picker looks at home inside the dashboard.
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import { Search } from 'lucide-react';
import { governanceAPI } from '../../../services/api';
import { WidgetEmpty, WidgetError, WidgetSkeleton } from './WidgetBase';

function _formatLabel(item) {
  if (!item) return '';
  const pr = item.pr_number;
  const title = item.title;
  const repo = item.repo_name;
  if (pr && title) return `#${pr} · ${title}`;
  if (repo && title) return `${repo}: ${title}`;
  if (title) return title;
  if (pr) return `#${pr}`;
  return item.change_id ? `${item.change_id.slice(0, 12)}…` : 'Unknown change';
}

export default function PRPicker({
  onSelect,
  limit = 25,
  placeholder = 'Search PRs by number or title…',
  autoFocus = false,
}) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [disabled, setDisabled] = useState(false);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [hovered, setHovered] = useState(0);
  const containerRef = useRef(null);

  // Load the recent-changes list once on mount. The endpoint already sets
  // ``Cache-Control: max-age=15, swr=60`` so dashboards opening multiple
  // PRPickers in the same view only hit the platform once per cycle.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    governanceAPI
      .getRecentChanges({ limit })
      .then((data) => {
        if (cancelled) return;
        if (data?.enabled === false) {
          setDisabled(true);
          setItems([]);
        } else {
          setDisabled(false);
          setItems(Array.isArray(data?.items) ? data.items : []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError('Unable to load recent changes. Try again in a moment.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [limit]);

  // Click-outside dismissal so the dropdown does not trap focus.
  useEffect(() => {
    if (!open) return undefined;
    function onClick(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setOpen(false);
      }
    }
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items.slice(0, 25);
    return items
      .filter((item) => {
        const haystack = [
          item.title,
          item.repo_name,
          item.change_id,
          item.pr_number ? `#${item.pr_number}` : '',
          item.pr_number ? String(item.pr_number) : '',
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        return haystack.includes(q);
      })
      .slice(0, 25);
  }, [items, query]);

  function handleSelect(item) {
    setQuery(_formatLabel(item));
    setOpen(false);
    if (onSelect) {
      onSelect({
        change_id: item.change_id,
        title: item.title,
        pr_number: item.pr_number,
        repo_name: item.repo_name,
      });
    }
  }

  function handleKeyDown(event) {
    if (!open) {
      if (event.key === 'ArrowDown' || event.key === 'Enter') setOpen(true);
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setHovered((h) => Math.min(filtered.length - 1, h + 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setHovered((h) => Math.max(0, h - 1));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (filtered[hovered]) handleSelect(filtered[hovered]);
    } else if (event.key === 'Escape') {
      setOpen(false);
    }
  }

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (disabled) {
    return (
      <WidgetEmpty message="Change view is not enabled for this environment." />
    );
  }
  if (!items.length) {
    return (
      <WidgetEmpty message="No recent Changes yet. Connect a repository to begin tracking AI-assisted PRs." />
    );
  }

  return (
    <div ref={containerRef} className="relative w-full">
      <div className="flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 focus-within:border-accent">
        <Search className="h-3.5 w-3.5 text-text-3" />
        <input
          type="text"
          value={query}
          autoFocus={autoFocus}
          onFocus={() => setOpen(true)}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
            setHovered(0);
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="flex-1 min-w-0 bg-transparent text-xs text-text outline-none placeholder:text-text-3"
          aria-label="Pick a PR by number or title"
        />
      </div>
      {open && filtered.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-60 w-full overflow-y-auto rounded-lg border border-border bg-surface shadow-lg">
          {filtered.map((item, idx) => (
            <li
              key={item.change_id || idx}
              role="option"
              aria-selected={idx === hovered}
              onMouseEnter={() => setHovered(idx)}
              onMouseDown={(event) => {
                event.preventDefault();
                handleSelect(item);
              }}
              className={`cursor-pointer px-3 py-2 text-xs transition-colors ${
                idx === hovered ? 'bg-accent/15 text-text' : 'text-text-2 hover:bg-surface-2'
              }`}
            >
              <div className="font-medium text-text">{_formatLabel(item)}</div>
              <div className="text-[10px] text-text-3">
                {item.repo_name || 'unknown repo'}
                {item.updated_at ? ` · ${new Date(item.updated_at).toLocaleDateString()}` : ''}
                {item.status ? ` · ${item.status}` : ''}
              </div>
            </li>
          ))}
        </ul>
      )}
      {open && filtered.length === 0 && (
        <div className="absolute z-20 mt-1 w-full rounded-lg border border-border bg-surface p-3 text-xs text-text-3">
          No PRs match that search.
        </div>
      )}
    </div>
  );
}

PRPicker.propTypes = {
  onSelect: PropTypes.func.isRequired,
  limit: PropTypes.number,
  placeholder: PropTypes.string,
  autoFocus: PropTypes.bool,
};
