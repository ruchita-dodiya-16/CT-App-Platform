import React, { useState, useRef, useEffect, useMemo } from "react";
import { ChevronDown, Check, Search, X, Lock } from "lucide-react";

/**
 * Fully custom themed dropdown — replaces native <select> so the option list
 * renders inside the app's dark theme instead of using OS-native styling.
 *
 * API is a drop-in replacement for the old native Select:
 *   <Select value={v} onChange={(e) => handler(e.target.value)}>
 *     <option value="a">Alpha</option>
 *   </Select>
 *
 * Also supports a declarative `options` prop:
 *   <Select value={v} onChange={...} options={[{value:"a",label:"Alpha"}]} />
 *
 * Pass `searchable` to show an inline filter input inside the dropdown:
 *   <Select searchable value={v} onChange={...} options={[...]} />
 */
export default function Select({
  value,
  onChange,
  children,
  options: optionsProp,
  className = "",
  id,
  disabled,
  placeholder,
  searchable = false,
  searchPlaceholder = "Search…",
  "aria-label": ariaLabel,
}) {
  const [open, setOpen]       = useState(false);
  const [query, setQuery]     = useState("");
  const ref                   = useRef(null);
  const listRef               = useRef(null);
  const searchRef             = useRef(null);

  const options = useMemo(() => {
    if (optionsProp) return optionsProp;
    const opts = [];
    React.Children.forEach(children, (child) => {
      if (!child || !child.props) return;
      opts.push({
        value:    child.props.value ?? "",
        label:    child.props.children ?? child.props.value ?? "",
        disabled: child.props.disabled,
      });
    });
    return opts;
  }, [children, optionsProp]);

  const filtered = useMemo(() => {
    if (!searchable || !query.trim()) return options;
    const q = query.toLowerCase();
    // When filtering, drop group-header rows whose entire group is hidden.
    const matchedValues = new Set(
      options
        .filter((o) => !o.isGroup && (
          String(o.label).toLowerCase().includes(q) ||
          String(o.value).toLowerCase().includes(q)
        ))
        .map((o) => o.value),
    );
    // Re-include group headers only when at least one sibling passes the filter.
    let lastGroupIdx = -1;
    const result = [];
    options.forEach((o, i) => {
      if (o.isGroup) { lastGroupIdx = i; return; }
      if (!matchedValues.has(o.value)) return;
      // Add the preceding group header the first time a member matches.
      if (lastGroupIdx >= 0 && !result.includes(options[lastGroupIdx])) {
        result.push(options[lastGroupIdx]);
      }
      result.push(o);
    });
    return result;
  }, [options, query, searchable]);

  const selected = options.find((o) => String(o.value) === String(value));

  /* ── Close on outside click / Escape ─────────────────────────── */
  useEffect(() => {
    if (!open) return;
    function handleClick(e) {
      if (ref.current && !ref.current.contains(e.target)) {
        setOpen(false);
        setQuery("");
      }
    }
    function handleKey(e) {
      if (e.key === "Escape") { setOpen(false); setQuery(""); }
    }
    document.addEventListener("mousedown", handleClick);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleClick);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  /* ── Auto-focus search input when opening ─────────────────────── */
  useEffect(() => {
    if (open && searchable && searchRef.current) {
      searchRef.current.focus();
    }
  }, [open, searchable]);

  /* ── Scroll active item into view ─────────────────────────────── */
  useEffect(() => {
    if (open && listRef.current) {
      const active = listRef.current.querySelector("[data-active='true']");
      if (active) active.scrollIntoView({ block: "nearest" });
    }
  }, [open]);

  function handleSelect(optValue) {
    if (disabled) return;
    setOpen(false);
    setQuery("");
    if (onChange) onChange({ target: { value: optValue } });
  }

  function handleClear(e) {
    e.stopPropagation();
    setQuery("");
    searchRef.current?.focus();
  }

  return (
    <div ref={ref} className={`relative ${className}`} id={id}>
      {/* ── Trigger button ─────────────────────────────────────────── */}
      <button
        type="button"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        onClick={() => !disabled && setOpen((o) => !o)}
        className={`flex w-full items-center justify-between rounded-md border bg-bg py-2.5 pl-3 pr-3 text-sm text-left outline-none transition-colors ${
          open
            ? "border-accent ring-1 ring-accent/30"
            : "border-border hover:border-border-hover"
        } ${disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}
      >
        <span className={`flex items-center gap-1.5 truncate ${selected ? "text-text" : "text-text-3"}`}>
          {selected?.private && <Lock size={11} className="shrink-0 text-text-3" />}
          {selected ? selected.label : placeholder || "Select…"}
        </span>
        <ChevronDown
          size={14}
          className={`ml-2 shrink-0 text-text-3 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {/* ── Dropdown panel ─────────────────────────────────────────── */}
      {open && (
        <div
          className="absolute z-50 mt-1 w-full rounded-md border border-border bg-surface shadow-xl"
          style={{ minWidth: "100%" }}
        >
          {/* Search input — shown only when searchable */}
          {searchable && (
            <div className="flex items-center gap-2 border-b border-border px-3 py-2">
              <Search size={13} className="shrink-0 text-text-3" />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={searchPlaceholder}
                className="flex-1 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
              />
              {query && (
                <button
                  type="button"
                  onClick={handleClear}
                  className="shrink-0 rounded p-0.5 text-text-3 hover:text-text"
                >
                  <X size={12} />
                </button>
              )}
            </div>
          )}

          {/* Option list */}
          <div
            ref={listRef}
            role="listbox"
            className="max-h-56 overflow-y-auto"
          >
            {filtered.length === 0 ? (
              <div className="px-3 py-5 text-center text-xs text-text-3">
                {query ? `No results for "${query}"` : "No options"}
              </div>
            ) : (
              filtered.map((opt, idx) => {
                // Render non-clickable group header rows
                if (opt.isGroup) {
                  return (
                    <div
                      key={`group-${idx}`}
                      className="flex items-center gap-2 px-3 pb-1 pt-3 first:pt-2"
                    >
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-text-3">
                        {opt.label}
                      </span>
                      <div className="flex-1 border-t border-border" />
                    </div>
                  );
                }

                const isActive = String(opt.value) === String(value);
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="option"
                    aria-selected={isActive}
                    data-active={isActive}
                    disabled={opt.disabled}
                    onClick={() => !opt.disabled && handleSelect(opt.value)}
                    className={`flex w-full items-center gap-2 px-3 py-2 text-sm text-left transition-colors ${
                      isActive
                        ? "bg-accent/10 text-accent-2"
                        : "text-text hover:bg-surface-2"
                    } ${opt.disabled ? "cursor-not-allowed opacity-40" : "cursor-pointer"}`}
                  >
                    {opt.private && (
                      <Lock size={11} className="shrink-0 text-text-3" />
                    )}
                    <span className="flex-1 truncate">{opt.label}</span>
                    {isActive && <Check size={13} className="shrink-0 text-accent-2" />}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
