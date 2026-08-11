/**
 * EntitySearchSelect — searchable dropdown for selecting a developer or team.
 *
 * Props:
 *   type: 'developer' | 'team'
 *   value: current selected id (user_id or team id)
 *   onSelect: (item) => void  — called with the full item object
 *   placeholder: string
 *   className: string
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import ReactDOM from 'react-dom';
import PropTypes from 'prop-types';
import { Search, ChevronDown, X, Users, User } from 'lucide-react';
import { metricsAPI } from '../../services/api';

function Avatar({ name, size = 'sm' }) {
  const initial = (name || '?')[0].toUpperCase();
  const sz = size === 'sm' ? 'h-6 w-6 text-[10px]' : 'h-8 w-8 text-xs';
  return (
    <div className={`${sz} shrink-0 flex items-center justify-center rounded-full bg-gradient-to-br from-accent to-violet font-bold text-white`}>
      {initial}
    </div>
  );
}

export default function EntitySearchSelect({
  type = 'developer',
  value,
  onSelect,
  placeholder,
  className = '',
  disabled = false,
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [selectedLabel, setSelectedLabel] = useState('');
  // Fixed-position dropdown coords — escape overflow:hidden widget cards
  const [dropdownStyle, setDropdownStyle] = useState({});
  const containerRef = useRef(null);
  const dropdownRef = useRef(null);
  const searchRef = useRef(null);
  // Prevents the label-resolution effect from triggering an infinite fetch loop
  const labelFetchedRef = useRef(false);

  const isDev = type === 'developer';
  const defaultPlaceholder = placeholder || (isDev ? 'Search developer…' : 'Search team…');

  const fetchItems = useCallback(async (q = '') => {
    setLoading(true);
    try {
      const params = q ? { search: q } : {};
      const res = isDev
        ? await metricsAPI.getDevelopers(params)
        : await metricsAPI.getTeams(params);
      setItems(isDev ? (res?.developers || []) : (res?.teams || []));
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [isDev]);

  // Fetch on open
  useEffect(() => {
    if (open) {
      fetchItems(search);
      setTimeout(() => searchRef.current?.focus(), 50);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Debounced search
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => fetchItems(search), 300);
    return () => clearTimeout(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, open]);

  // Close on outside click — must also exclude the portal dropdown div
  useEffect(() => {
    const handler = (e) => {
      const inContainer = containerRef.current?.contains(e.target);
      const inDropdown = dropdownRef.current?.contains(e.target);
      if (!inContainer && !inDropdown) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  // Recompute dropdown position when open changes or on scroll/resize
  useEffect(() => {
    if (!open || !containerRef.current) return;
    function computePos() {
      const rect = containerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const dropW = Math.max(rect.width, 260);
      // Align right edge with trigger's right edge, flip left if needed
      let left = rect.right - dropW;
      if (left < 8) left = rect.left;
      setDropdownStyle({
        position: 'fixed',
        top: rect.bottom + 4,
        left,
        width: dropW,
        zIndex: 9999,
      });
    }
    computePos();
    window.addEventListener('scroll', computePos, true);
    window.addEventListener('resize', computePos);
    return () => {
      window.removeEventListener('scroll', computePos, true);
      window.removeEventListener('resize', computePos);
    };
  }, [open]);

  // Resolve display label from value.
  // When a value is pre-set (e.g. DevDetail "Switch developer") but items haven't
  // been fetched yet, trigger a silent fetch so we can show the name instead of "#1".
  useEffect(() => {
    if (!value) { setSelectedLabel(''); return; }
    const existing = items.find((i) => (isDev ? i.user_id : i.id) === value);
    if (existing) {
      setSelectedLabel(isDev ? (existing.name || existing.email) : (existing.display_name || existing.name));
      labelFetchedRef.current = true;
    } else if (!labelFetchedRef.current) {
      // Items not loaded — fetch once to resolve the label
      labelFetchedRef.current = true;
      fetchItems('');
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, items]);

  function handleSelect(item) {
    onSelect(item);
    setSelectedLabel(isDev ? (item.name || item.email) : (item.display_name || item.name));
    setOpen(false);
    setSearch('');
  }

  function handleClear(e) {
    e.stopPropagation();
    onSelect(null);
    setSelectedLabel('');
  }

  return (
    <div ref={containerRef} className={`relative ${className}`}>
      {/* Trigger button */}
      <button
        type="button"
        disabled={disabled}
        onClick={() => {
          // Compute dropdown position synchronously so it renders at the correct
          // coordinates on the very first paint — eliminates the position-jump flicker.
          if (!open && containerRef.current) {
            const rect = containerRef.current.getBoundingClientRect();
            const dropW = Math.max(rect.width, 260);
            let left = rect.right - dropW;
            if (left < 8) left = rect.left;
            setDropdownStyle({
              position: 'fixed',
              top: rect.bottom + 4,
              left,
              width: dropW,
              zIndex: 9999,
            });
          }
          setOpen((v) => !v);
        }}
        className={`flex w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-sm transition-colors text-left ${
          disabled
            ? 'border-border bg-surface opacity-50 cursor-not-allowed'
            : open
              ? 'border-accent bg-accent/5 text-text'
              : 'border-border bg-bg text-text hover:border-border-hover'
        }`}
      >
        <span className="shrink-0 text-text-3">
          {isDev ? <User className="h-3.5 w-3.5" /> : <Users className="h-3.5 w-3.5" />}
        </span>
        <span className={`flex-1 truncate text-xs ${selectedLabel ? 'text-text' : 'text-text-3'}`}>
          {selectedLabel || defaultPlaceholder}
        </span>
        {value && (
          <button type="button" onClick={handleClear} className="shrink-0 text-text-3 hover:text-red-400">
            <X className="h-3 w-3" />
          </button>
        )}
        <ChevronDown className={`h-3 w-3 shrink-0 text-text-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {/* Dropdown — rendered via portal so it escapes overflow:hidden widget cards */}
      {open && ReactDOM.createPortal(
        <div ref={dropdownRef} style={dropdownStyle} className="rounded-xl border border-border bg-surface shadow-2xl">
          {/* Search input */}
          <div className="flex items-center gap-2 border-b border-border px-3 py-2">
            <Search className="h-3.5 w-3.5 shrink-0 text-text-3" />
            <input
              ref={searchRef}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={`Search ${isDev ? 'developers' : 'teams'}…`}
              className="flex-1 bg-transparent text-xs text-text placeholder:text-text-3 outline-none"
            />
            {search && (
              <button onClick={() => setSearch('')} className="shrink-0 text-text-3 hover:text-text">
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          {/* List */}
          <div className="max-h-60 overflow-y-auto">
            {loading ? (
              <div className="flex items-center justify-center py-6 text-xs text-text-3">
                <div className="mr-2 h-3 w-3 animate-spin rounded-full border border-border border-t-accent" />
                Loading…
              </div>
            ) : items.length === 0 ? (
              <div className="py-6 text-center text-xs text-text-3">
                {search ? `No ${isDev ? 'developers' : 'teams'} found` : `No ${isDev ? 'developers' : 'teams'} available`}
              </div>
            ) : (
              items.map((item) => {
                const itemId = isDev ? item.user_id : item.id;
                const isSelected = itemId === value;
                return (
                  <button
                    key={itemId}
                    type="button"
                    onClick={() => handleSelect(item)}
                    className={`flex w-full items-center gap-2.5 px-3 py-2.5 text-left transition-colors hover:bg-surface-2 ${
                      isSelected ? 'bg-accent/10' : ''
                    }`}
                  >
                    {isDev ? (
                      <>
                        <Avatar name={item.name || item.email} />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-medium text-text">{item.name || item.email}</div>
                          {item.name && (
                            <div className="truncate text-[10px] text-text-3">{item.email}</div>
                          )}
                        </div>
                        <div className="shrink-0 text-right">
                          {item.trace_count > 0 && (
                            <span className="text-[10px] text-text-3">{item.trace_count} traces</span>
                          )}
                        </div>
                      </>
                    ) : (
                      <>
                        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-surface-2 border border-border">
                          <Users className="h-3 w-3 text-text-2" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-xs font-medium text-text">
                            {item.display_name || item.name}
                          </div>
                          <div className="text-[10px] text-text-3">
                            {item.member_count} member{item.member_count !== 1 ? 's' : ''}
                            {item.trace_count > 0 && ` · ${item.trace_count} traces`}
                          </div>
                        </div>
                      </>
                    )}
                    {isSelected && (
                      <span className="shrink-0 text-accent-2 text-[10px] font-semibold">✓</span>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}

EntitySearchSelect.propTypes = {
  type: PropTypes.oneOf(['developer', 'team']),
  value: PropTypes.oneOfType([PropTypes.number, PropTypes.string]),
  onSelect: PropTypes.func.isRequired,
  placeholder: PropTypes.string,
  className: PropTypes.string,
  disabled: PropTypes.bool,
};
