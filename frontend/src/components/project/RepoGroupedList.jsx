/**
 * RepoGroupedList — grouped, searchable, collapsible repository picker.
 *
 * Renders a list of repos grouped by (provider, VCS organisation).
 * Automatically shows provider filter pills when there are 2+ providers,
 * and collapsible section headers when there are 2+ orgs.
 * When there is only a single provider and a single org the list renders
 * flat — no extra chrome.
 *
 * Props:
 *   repos            {object[]}  Full list of repo objects to render.
 *   loading          {boolean}   Show skeleton loading rows.
 *   selectedKeys     {Set<string>} Keys (full_name || name) currently selected.
 *   onToggle         {(repo) => void} Called when a row is clicked.
 *   searchValue      {string}    Controlled search string (optional — internal state used if omitted).
 *   onSearchChange   {(v) => void} Controlled search setter (optional).
 *   excludeKeys      {Set<string>} Repo keys to hide (e.g. already linked repos).
 *   fallbackProvider {string}    Provider tag used when repo.provider is absent.
 *   emptyNode        {ReactNode} Shown when repos is empty.
 *   maxHeight        {string}    Tailwind max-height class for the scroll area (default "max-h-80").
 *   searchPlaceholder{string}    Placeholder text for the search input.
 *   className        {string}    Extra class for the outer wrapper.
 */

import React, { useState, useMemo } from "react";
import {
  Building2,
  Check,
  ChevronDown,
  ChevronRight,
  Globe,
  Lock,
  Search,
  X,
} from "lucide-react";
import { Skeleton } from "../Skeleton.jsx";

// ─── Helpers (exported so pages can use them if needed) ──────────────────────

export const PROVIDER_LABELS = {
  github:       "GitHub",
  azure_devops: "Azure DevOps",
  gitlab:       "GitLab",
  bitbucket:    "Bitbucket",
};

/** Resolve the VCS-org owner string from a repo object. */
export function getRepoOwner(r) {
  return (
    (typeof r.owner === "object" ? r.owner?.login : r.owner) ||
    (r.full_name || r.name || "").split("/")[0] ||
    "Unknown"
  );
}

/** Group a flat repo array into [{ provider, owner, repos[] }] sorted by provider+owner. */
export function groupReposByProviderOrg(repos, fallbackProvider) {
  const map = {};
  for (const r of repos) {
    const provider = r.provider || fallbackProvider || "github";
    const owner    = getRepoOwner(r);
    const key      = `${provider}::${owner}`;
    if (!map[key]) map[key] = { provider, owner, repos: [] };
    map[key].repos.push(r);
  }
  return Object.values(map).sort((a, b) =>
    `${a.provider}${a.owner}`.localeCompare(`${b.provider}${b.owner}`)
  );
}

// ─── Component ───────────────────────────────────────────────────────────────

export default function RepoGroupedList({
  repos            = [],
  loading          = false,
  selectedKeys     = new Set(),
  onToggle,
  searchValue:     controlledSearch,
  onSearchChange:  controlledSearchChange,
  excludeKeys      = new Set(),
  fallbackProvider,
  emptyNode,
  maxHeight        = "max-h-80",
  searchPlaceholder = "Search repositories…",
  className        = "",
}) {
  // Search can be controlled (parent manages state) or uncontrolled (internal).
  const [internalSearch, setInternalSearch] = useState("");
  const searchValue    = controlledSearch    ?? internalSearch;
  const onSearchChange = controlledSearchChange ?? setInternalSearch;

  // Provider filter pill selection and group collapse map.
  const [activeProvider,  setActiveProvider]  = useState(null);
  const [collapsedGroups, setCollapsedGroups] = useState(new Set());

  function toggleGroup(key) {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  // Repos after applying excludeKeys.
  const visibleRepos = useMemo(
    () => repos.filter((r) => !excludeKeys.has(r.full_name || r.name)),
    [repos, excludeKeys],
  );

  // All groups (un-filtered) — used to build provider pills.
  const allGroups = useMemo(
    () => groupReposByProviderOrg(visibleRepos, fallbackProvider),
    [visibleRepos, fallbackProvider],
  );

  // Summary of unique providers + total repo count per provider.
  const providerSummary = useMemo(() => {
    const map = {};
    for (const g of allGroups) {
      if (!map[g.provider]) map[g.provider] = 0;
      map[g.provider] += g.repos.length;
    }
    return Object.entries(map).map(([provider, count]) => ({ provider, count }));
  }, [allGroups]);

  // Filtered + provider-scoped groups shown in the list.
  const filteredGroups = useMemo(() => {
    let filtered = visibleRepos;
    if (searchValue.trim()) {
      const q = searchValue.toLowerCase();
      filtered = filtered.filter(
        (r) =>
          (r.full_name || r.name || "").toLowerCase().includes(q) ||
          (getRepoOwner(r) || "").toLowerCase().includes(q),
      );
    }
    const groups = groupReposByProviderOrg(filtered, fallbackProvider);
    return activeProvider
      ? groups.filter((g) => g.provider === activeProvider)
      : groups;
  }, [visibleRepos, searchValue, fallbackProvider, activeProvider]);

  // ── Loading skeleton ──────────────────────────────────────────────────────
  if (loading) {
    return (
      <div className={`space-y-2 ${className}`}>
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="flex items-center gap-3 rounded-md border border-border bg-bg px-4 py-3">
            <Skeleton className="h-5 w-5 rounded" />
            <Skeleton className="h-4 w-48 rounded" />
            <Skeleton className="ml-auto h-4 w-20 rounded-full" />
          </div>
        ))}
      </div>
    );
  }

  // ── Empty state ───────────────────────────────────────────────────────────
  if (repos.length === 0) {
    return emptyNode ? (
      <div className={className}>{emptyNode}</div>
    ) : (
      <div className={`rounded-md border border-dashed border-border bg-bg/50 py-10 text-center ${className}`}>
        <p className="text-sm text-text-3">No repositories found.</p>
      </div>
    );
  }

  // ── Main render ───────────────────────────────────────────────────────────
  return (
    <div className={`space-y-3 ${className}`}>

      {/* Search bar */}
      <div className="relative">
        <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-3" />
        <input
          value={searchValue}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder={searchPlaceholder}
          className="w-full rounded-md border border-border bg-bg py-2 pl-9 pr-8 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
        />
        {searchValue && (
          <button
            onClick={() => onSearchChange("")}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-text-3 hover:text-text"
          >
            <X size={14} />
          </button>
        )}
      </div>

      {/* Provider filter pills — only rendered when there are 2+ providers */}
      {providerSummary.length > 1 && (
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => setActiveProvider(null)}
            className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
              activeProvider === null
                ? "border-accent bg-accent/10 text-accent-2"
                : "border-border bg-surface-2 text-text-3 hover:text-text"
            }`}
          >
            All
            <span className="rounded-full bg-surface-3 px-1.5 py-0.5 text-[10px]">
              {visibleRepos.length}
            </span>
          </button>
          {providerSummary.map(({ provider, count }) => (
            <button
              key={provider}
              onClick={() =>
                setActiveProvider(provider === activeProvider ? null : provider)
              }
              className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                activeProvider === provider
                  ? "border-accent bg-accent/10 text-accent-2"
                  : "border-border bg-surface-2 text-text-3 hover:text-text"
              }`}
            >
              {PROVIDER_LABELS[provider] || provider}
              <span className="rounded-full bg-surface-3 px-1.5 py-0.5 text-[10px]">
                {count}
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Grouped repo list */}
      <div className="overflow-hidden rounded-md border border-border bg-bg">
        {filteredGroups.length === 0 ? (
          <p className="py-8 text-center text-xs text-text-3">
            {searchValue
              ? `No repos match "${searchValue}"`
              : "No repositories available."}
          </p>
        ) : (
          <div className={`${maxHeight} overflow-y-auto`}>
            {filteredGroups.map((group, gi) => {
              const groupKey        = `${group.provider}::${group.owner}`;
              const isCollapsed     = collapsedGroups.has(groupKey);
              // Collapsible only when there are 2+ groups visible — but always
              // show the header so the org context is never hidden.
              const canCollapse     = filteredGroups.length > 1;
              const selectedInGroup = group.repos.filter((r) =>
                selectedKeys.has(r.full_name || r.name)
              ).length;

              return (
                <div key={groupKey} className={gi > 0 ? "border-t border-border" : ""}>

                  {/* Org group header — always rendered so users always see which org they're in */}
                  <div
                    role={canCollapse ? "button" : undefined}
                    tabIndex={canCollapse ? 0 : undefined}
                    onClick={canCollapse ? () => toggleGroup(groupKey) : undefined}
                    onKeyDown={canCollapse
                      ? (e) => { if (e.key === "Enter" || e.key === " ") toggleGroup(groupKey); }
                      : undefined
                    }
                    className={[
                      "flex w-full items-center gap-3 bg-surface-2/60 px-4 py-2.5 text-left",
                      canCollapse ? "cursor-pointer transition-colors hover:bg-surface-2" : "cursor-default",
                    ].join(" ")}
                  >
                    <Building2 size={14} className="shrink-0 text-text-3" />
                    <div className="flex flex-1 items-center gap-2 min-w-0">
                      {providerSummary.length > 1 && (
                        <>
                          <span className="text-xs text-text-3">
                            {PROVIDER_LABELS[group.provider] || group.provider}
                          </span>
                          <span className="text-xs text-text-3">/</span>
                        </>
                      )}
                      <span className="truncate text-sm font-semibold text-text">
                        {group.owner}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      {selectedInGroup > 0 && (
                        <span className="rounded-full bg-accent/15 px-2 py-0.5 text-[11px] font-medium text-accent-2">
                          {selectedInGroup} selected
                        </span>
                      )}
                      <span className="text-xs text-text-3">
                        {group.repos.length} repo{group.repos.length !== 1 ? "s" : ""}
                      </span>
                      {canCollapse && (
                        isCollapsed
                          ? <ChevronRight size={14} className="text-text-3" />
                          : <ChevronDown  size={14} className="text-text-3" />
                      )}
                    </div>
                  </div>

                  {/* Repo rows */}
                  {!isCollapsed && (
                    <div className="divide-y divide-border/40">
                      {group.repos.map((r) => {
                        const key      = r.full_name || r.name;
                        const selected = selectedKeys.has(key);
                        return (
                          <button
                            key={key}
                            onClick={() => onToggle?.(r)}
                            className={`flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors ${
                              selected ? "bg-accent/[0.08]" : "hover:bg-surface-2/50"
                            }`}
                          >
                            {/* Checkbox */}
                            <div
                              className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                                selected
                                  ? "border-accent bg-accent text-white"
                                  : "border-border bg-bg"
                              }`}
                            >
                              {selected && <Check size={10} />}
                            </div>

                            {/* Repo name + visibility icon */}
                            <div className="flex flex-1 items-center gap-1.5 min-w-0">
                              <span
                                className={`truncate text-sm ${
                                  selected ? "font-medium text-text" : "text-text-2"
                                }`}
                              >
                                {r.name || key}
                              </span>
                              {r.private
                                ? <Lock  size={10} className="shrink-0 text-text-3" />
                                : <Globe size={10} className="shrink-0 text-text-3" />
                              }
                            </div>

                            {/* Default branch pill */}
                            {r.default_branch && (
                              <span className="shrink-0 rounded bg-surface-2 px-2 py-0.5 font-mono text-[10px] text-text-3">
                                {r.default_branch}
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
