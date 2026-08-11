import React, { useState, useMemo, useEffect, useRef, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { useAPI } from "../hooks/useAPI.js";
import { useEnvironments } from "../hooks/useEnvironments.js";
import { FULL_COLOR_PALETTE } from "../utils/environments.js";
import { projectAnalysisAPI } from "../services/api.js";
import { Button, Badge, EmptyState } from "../components/ui/index.js";
import { BoneYardSkeleton } from "../components/Skeleton.jsx";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import { showToast } from "../components/Toast.jsx";
import {
  Plus,
  FolderOpen,
  GitBranch,
  Clock,
  ArrowRight,
  Search,
  X,
  LayoutGrid,
  List,
  Loader2,
  MoreHorizontal,
  Pencil,
  Check,
  Archive,
  PlayCircle,
  ChevronDown,
  ChevronRight,
  Tag,
  ArrowUpDown,
  GripVertical,
} from "lucide-react";

// ─── localStorage keys ────────────────────────────────────────────────────────
const VIEW_PREF_KEY  = "ct_projects_view";
const SORT_PREF_KEY  = "ct_projects_sort";
const COLL_PREF_KEY  = "ct_projects_collapsed_envs"; // JSON array of collapsed group values

// ─── Sort options ─────────────────────────────────────────────────────────────
const SORT_OPTIONS = [
  { key: "updated",      label: "Last Updated" },
  { key: "name_asc",     label: "Name A → Z" },
  { key: "name_desc",    label: "Name Z → A" },
  { key: "created_desc", label: "Created (newest)" },
  { key: "created_asc",  label: "Created (oldest)" },
  { key: "repos_desc",   label: "Most Repos" },
];

function sortProjects(list, sortKey) {
  const a = [...list];
  switch (sortKey) {
    case "name_asc":     return a.sort((x, y) => (x.name || "").localeCompare(y.name || ""));
    case "name_desc":    return a.sort((x, y) => (y.name || "").localeCompare(x.name || ""));
    case "created_desc": return a.sort((x, y) => (y.id || 0) - (x.id || 0));
    case "created_asc":  return a.sort((x, y) => (x.id || 0) - (y.id || 0));
    case "repos_desc":   return a.sort((x, y) => (y.repo_count || 0) - (x.repo_count || 0));
    default: // "updated" — most recent first
      return a.sort((x, y) => {
        const xd = x.updated_at ? new Date(x.updated_at).getTime() : 0;
        const yd = y.updated_at ? new Date(y.updated_at).getTime() : 0;
        return yd - xd;
      });
  }
}

// ─── Neutral env tag — always gray, never colored ─────────────────────────────
function EnvPill({ label }) {
  if (!label) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded border border-border bg-surface-2 px-1.5 py-0.5 text-[10px] text-text-3 font-medium">
      <Tag size={9} className="shrink-0" />
      {label}
    </span>
  );
}

// ─── Skeleton / analysis badges (unchanged) ───────────────────────────────────
function ProjectsInitialSkeleton() {
  return (
    <div className="space-y-4">
      <div className="flex gap-3">
        <div className="h-9 w-64 rounded-md bg-surface-2 animate-pulse" />
        <div className="h-9 w-32 rounded-md bg-surface-2 animate-pulse" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {[1, 2, 3, 4, 5, 6].map((i) => (
          <div key={i} className="rounded-lg border border-border bg-surface p-5 space-y-3">
            <div className="flex justify-between">
              <div className="h-10 w-10 rounded-lg bg-surface-2 animate-pulse" />
              <div className="h-5 w-14 rounded-full bg-surface-2 animate-pulse" />
            </div>
            <div className="h-4 w-32 rounded bg-surface-2 animate-pulse" />
            <div className="h-3 w-full rounded bg-surface-2 animate-pulse" />
            <div className="h-3 w-2/3 rounded bg-surface-2 animate-pulse" />
          </div>
        ))}
      </div>
    </div>
  );
}

function AnalysisBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-amber/30 bg-amber/10 px-2 py-0.5 text-[10px] font-medium text-amber">
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber" />
      Analyzing…
    </span>
  );
}

function PRProgressBadge({ project }) {
  const activeCount = Number(project?.pr_in_progress_count || 0);
  if (activeCount <= 0) return null;
  const totalCount = Number(project?.pr_total_count || 0);
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-amber/30 bg-amber/10 px-2 py-0.5 text-[10px] font-medium text-amber">
      <Loader2 size={10} className="animate-spin" />
      PR {activeCount}/{totalCount || activeCount} in progress
    </span>
  );
}

// ─── ProjectCard ──────────────────────────────────────────────────────────────
function ProjectCard({ project, view, isAnalyzing, canWrite, envLabel, onRename, onArchive }) {
  const nav = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [newName,  setNewName]  = useState(project.display_name || project.name || "");
  const menuRef  = useRef(null);
  const inputRef = useRef(null);

  const isDraft     = project.status === "draft";
  const cardTarget  = isDraft ? `/projects/new?resume=${project.id}` : `/projects/${project.id}`;

  useEffect(() => {
    if (!menuOpen) return;
    function handler(e) {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [menuOpen]);

  useEffect(() => {
    if (renaming) inputRef.current?.focus();
  }, [renaming]);

  function handleRenameStart(e) {
    e.stopPropagation();
    setMenuOpen(false);
    setNewName(project.display_name || project.name || "");
    setRenaming(true);
  }

  function handleRenameSubmit(e) {
    e?.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed || trimmed === (project.display_name || project.name)) {
      setRenaming(false);
      return;
    }
    onRename(project.id, trimmed);
    setRenaming(false);
  }

  function handleRenameKeyDown(e) {
    if (e.key === "Escape") { setRenaming(false); e.stopPropagation(); }
    if (e.key === "Enter")  { handleRenameSubmit(); e.stopPropagation(); }
  }

  const threeDotsMenu = (forGrid) => canWrite && !isDraft && (
    <div className="relative" ref={menuRef} onClick={(e) => e.stopPropagation()}>
      <button
        aria-label="Project options"
        onClick={(e) => { e.stopPropagation(); setMenuOpen((v) => !v); }}
        className="flex h-7 w-7 items-center justify-center rounded text-text-3 hover:bg-surface-2 hover:text-text transition-colors"
      >
        <MoreHorizontal size={15} />
      </button>
      {menuOpen && (
        <div className="absolute right-0 top-8 z-50 w-36 rounded-md border border-border bg-surface shadow-lg py-1">
          <button
            onClick={handleRenameStart}
            className="flex w-full items-center gap-2 px-3 py-2 text-xs text-text hover:bg-surface-2 transition-colors"
          >
            <Pencil size={12} /> Rename
          </button>
          {forGrid && project.status !== "archived" && onArchive && (
            <button
              onClick={(e) => { e.stopPropagation(); setMenuOpen(false); onArchive(project.id); }}
              className="flex w-full items-center gap-2 px-3 py-2 text-xs text-text hover:bg-surface-2 transition-colors"
            >
              <Archive size={12} /> Archive
            </button>
          )}
          {forGrid && project.status === "archived" && onArchive && (
            <button
              onClick={(e) => { e.stopPropagation(); setMenuOpen(false); onArchive(project.id, "active"); }}
              className="flex w-full items-center gap-2 px-3 py-2 text-xs text-text hover:bg-surface-2 transition-colors"
            >
              <Archive size={12} /> Unarchive
            </button>
          )}
        </div>
      )}
    </div>
  );

  const projectNameDisplay = renaming ? (
    <form onSubmit={handleRenameSubmit} onClick={(e) => e.stopPropagation()} className="flex items-center gap-1.5">
      <input
        ref={inputRef}
        value={newName}
        onChange={(e) => setNewName(e.target.value)}
        onKeyDown={handleRenameKeyDown}
        onBlur={handleRenameSubmit}
        className="rounded border border-accent/50 bg-surface-2 px-2 py-0.5 text-sm font-semibold text-text focus:outline-none focus:ring-1 focus:ring-accent min-w-0 max-w-[200px]"
      />
      <button type="submit" className="text-accent-2 hover:text-accent" aria-label="Save">
        <Check size={13} />
      </button>
    </form>
  ) : (
    <span className="font-semibold text-sm text-text group-hover:text-accent-2 transition-colors">
      {project.display_name || project.name}
    </span>
  );

  const folderIconCls = isDraft
    ? "bg-accent/5 text-text-3"
    : isAnalyzing
      ? "bg-amber/10 text-amber"
      : "bg-accent/10 text-accent-2 group-hover:bg-accent/20";

  const cardBorderCls = isDraft
    ? "border-dashed border-accent/30 hover:border-accent/50"
    : isAnalyzing
      ? "border-amber/30 hover:border-amber/50"
      : "border-border hover:border-accent/30";

  if (view === "list") {
    return (
      <div className={`group flex w-full items-center gap-4 rounded-lg border bg-surface px-5 py-4 text-left transition-all hover:shadow-sm ${cardBorderCls}`}>
        <button onClick={() => !renaming && nav(cardTarget)} className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg focus:outline-none" tabIndex={-1} aria-hidden="true" style={{ background: "transparent" }}>
          <div className={`flex h-10 w-10 items-center justify-center rounded-lg transition-colors ${folderIconCls}`}>
            <FolderOpen size={18} />
          </div>
        </button>
        <button onClick={() => !renaming && nav(cardTarget)} className="min-w-0 flex-1 text-left focus:outline-none">
          <div className="flex items-center gap-2.5 flex-wrap">
            {projectNameDisplay}
            {isDraft ? (
              <Badge variant="inactive">Draft</Badge>
            ) : (
              <Badge variant={project.status === "active" ? "connected" : "inactive"}>
                {project.status || "active"}
              </Badge>
            )}
            {isAnalyzing && <AnalysisBadge />}
            <PRProgressBadge project={project} />
          </div>
          {isDraft ? (
            <p className="mt-0.5 text-xs text-accent-2">Continue project setup →</p>
          ) : project.description ? (
            <p className="mt-0.5 text-xs text-text-2 truncate max-w-lg">{project.description}</p>
          ) : null}
        </button>
        <div className="flex shrink-0 items-center gap-3 text-xs text-text-3">
          {!isDraft && project.repo_count != null && (
            <span className="inline-flex items-center gap-1.5">
              <GitBranch size={12} /> {project.repo_count}
            </span>
          )}
          {envLabel && <EnvPill label={envLabel} />}
          {project.updated_at && (
            <span className="inline-flex items-center gap-1.5">
              <Clock size={12} /> {new Date(project.updated_at).toLocaleDateString()}
            </span>
          )}
          {threeDotsMenu(false)}
          <ArrowRight size={14} className="text-text-3 opacity-0 transition-opacity group-hover:opacity-100" onClick={() => nav(cardTarget)} />
        </div>
      </div>
    );
  }

  // Grid card
  return (
    <div
      onClick={() => !renaming && nav(cardTarget)}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); !renaming && nav(cardTarget); } }}
      className={`group flex flex-col rounded-lg border bg-surface p-5 text-left transition-all hover:shadow-sm cursor-pointer ${cardBorderCls}`}
    >
      <div className="flex items-start justify-between mb-3">
        <button onClick={() => !renaming && nav(cardTarget)} className="flex h-10 w-10 items-center justify-center rounded-lg focus:outline-none">
          <div className={`flex h-10 w-10 items-center justify-center rounded-lg transition-colors ${folderIconCls}`}>
            <FolderOpen size={18} />
          </div>
        </button>
        <div className="flex items-center gap-1.5">
          {isAnalyzing && <AnalysisBadge />}
          <PRProgressBadge project={project} />
          {isDraft ? (
            <Badge variant="inactive">Draft</Badge>
          ) : !isAnalyzing && (
            <Badge variant={project.status === "active" ? "connected" : "inactive"}>
              {project.status || "active"}
            </Badge>
          )}
          {threeDotsMenu(true)}
        </div>
      </div>
      <button onClick={() => !renaming && nav(cardTarget)} className="text-left focus:outline-none">
        <h3 className="font-semibold text-sm text-text group-hover:text-accent-2 transition-colors line-clamp-1">
          {renaming ? null : (project.display_name || project.name)}
        </h3>
      </button>
      {renaming && <div className="mb-1">{projectNameDisplay}</div>}
      <p className="mt-0.5 text-[10px] font-mono text-text-3">{project.slug}</p>
      {isDraft ? (
        <p className="mt-2 text-xs text-accent-2 flex items-center gap-1">
          <PlayCircle size={11} /> Continue setup to activate
        </p>
      ) : project.description ? (
        <p className="mt-2 text-xs text-text-2 line-clamp-2 leading-relaxed">{project.description}</p>
      ) : null}
      <div className="mt-auto pt-4 flex items-center gap-4 border-t border-border text-xs text-text-3">
        {!isDraft && project.repo_count != null && (
          <span className="inline-flex items-center gap-1">
            <GitBranch size={11} /> {project.repo_count} repos
          </span>
        )}
        {envLabel && <EnvPill label={envLabel} />}
        {project.updated_at && (
          <span className="inline-flex items-center gap-1 ml-auto cursor-pointer" onClick={() => !renaming && nav(cardTarget)}>
            <Clock size={11} /> {new Date(project.updated_at).toLocaleDateString()}
          </span>
        )}
      </div>
    </div>
  );
}

// ─── Collapsible env section ──────────────────────────────────────────────────
function EnvSection({ envValue, envLabel, projects, view, isCollapsed, onToggle, canWrite, onRename, onArchive }) {
  const hasRunning = projects.some((p) => p.any_in_progress);

  return (
    <div>
      {/* Section header */}
      <button
        onClick={() => onToggle(envValue)}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-surface-2/50 transition-colors mb-2"
      >
        {isCollapsed
          ? <ChevronRight size={13} className="shrink-0 text-text-3" />
          : <ChevronDown  size={13} className="shrink-0 text-text-3" />
        }
        {envValue === "__none__" ? (
          <span className="text-xs font-semibold text-text-3">No Environment</span>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-text-2">
            <Tag size={10} className="text-text-3" />
            {envLabel}
          </span>
        )}
        <span className="ml-1 text-[10px] text-text-3">({projects.length})</span>
        {/* Amber pulse dot — visible only when collapsed and at least one analysis is running */}
        {isCollapsed && hasRunning && (
          <span className="ml-1 flex items-center gap-1 rounded-full bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-400">
            <span className="relative flex h-1.5 w-1.5">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-400 opacity-75" />
              <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-amber-400" />
            </span>
            running
          </span>
        )}
      </button>

      {/* Cards */}
      {!isCollapsed && (
        view === "grid" ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((p) => (
              <ProjectCard
                key={p.id}
                project={p}
                view="grid"
                isAnalyzing={p.any_in_progress}
                envLabel={envValue === "__none__" ? null : envLabel}
                canWrite={canWrite}
                onRename={onRename}
                onArchive={onArchive}
              />
            ))}
          </div>
        ) : (
          <div className="space-y-2">
            {projects.map((p) => (
              <ProjectCard
                key={p.id}
                project={p}
                view="list"
                isAnalyzing={p.any_in_progress}
                envLabel={envValue === "__none__" ? null : envLabel}
                canWrite={canWrite}
                onRename={onRename}
                onArchive={onArchive}
              />
            ))}
          </div>
        )
      )}
    </div>
  );
}

// ─── Sort dropdown ─────────────────────────────────────────────────────────────
function SortDropdown({ value, onChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    function h(e) { if (ref.current && !ref.current.contains(e.target)) setOpen(false); }
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);

  const current = SORT_OPTIONS.find((o) => o.key === value) || SORT_OPTIONS[0];

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1.5 rounded-md border border-border bg-bg px-3 py-1.5 text-xs text-text-2 hover:text-text transition-colors"
      >
        <ArrowUpDown size={12} className="text-text-3" />
        {current.label}
        <ChevronDown size={11} className="text-text-3" />
      </button>
      {open && (
        <div className="absolute right-0 top-9 z-50 w-44 rounded-md border border-border bg-surface shadow-lg py-1">
          {SORT_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              onClick={() => { onChange(opt.key); setOpen(false); }}
              className={`flex w-full items-center gap-2 px-3 py-2 text-xs transition-colors ${
                opt.key === value
                  ? "bg-accent/10 text-accent-2 font-medium"
                  : "text-text hover:bg-surface-2"
              }`}
            >
              {opt.key === value && <Check size={11} className="shrink-0" />}
              <span className={opt.key === value ? "" : "ml-4"}>{opt.label}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Manage Environments modal ────────────────────────────────────────────────
function ManageEnvironmentsModal({
  open, onClose, environments, saving,
  onAdd, onRemove, onReorder, onColorChange,
}) {
  const [newLabel,    setNewLabel]    = useState("");
  const [adding,      setAdding]      = useState(false);
  const [pickerOpen,  setPickerOpen]  = useState(null); // env.value with open picker
  const [dragSrc,     setDragSrc]     = useState(null); // dragged index (for visuals)
  const [dragOver,    setDragOver]    = useState(null); // current drop-target index
  const dragSrcRef = useRef(null);   // sync ref so drop works even within first rAF
  const inputRef   = useRef(null);

  useEffect(() => { if (adding) inputRef.current?.focus(); }, [adding]);

  if (!open) return null;

  async function handleAdd() {
    const label = newLabel.trim();
    if (!label) { setAdding(false); return; }
    await onAdd(label);
    setNewLabel("");
    setAdding(false);
  }

  // ── Drag-and-drop handlers ──────────────────────────────────────────────
  function handleDragStart(e, index) {
    e.dataTransfer.effectAllowed = "move";
    dragSrcRef.current = index;
    // Defer the React state update so the browser captures the element at full
    // opacity as the native drag ghost — the element fades after the ghost is taken.
    requestAnimationFrame(() => setDragSrc(index));
  }

  function handleDragOver(e, index) {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    if (index !== dragSrcRef.current) setDragOver(index);
  }

  function handleDrop(e, index) {
    e.preventDefault();
    const src = dragSrcRef.current;
    setDragSrc(null); setDragOver(null); dragSrcRef.current = null;
    if (src == null || src === index) return;
    const next = [...(environments || [])];
    const [item] = next.splice(src, 1);
    next.splice(index, 0, item);
    onReorder(next.map((env) => env.value));
  }

  function handleDragEnd() {
    setDragSrc(null); setDragOver(null); dragSrcRef.current = null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
      onClick={(e) => {
        if (pickerOpen) { setPickerOpen(null); return; }
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full max-w-sm rounded-xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <div className="flex items-center gap-2">
            <Tag size={15} className="text-text-3" />
            <h2 className="text-sm font-semibold text-text">Manage Environments</h2>
          </div>
          <button onClick={onClose} className="rounded p-1 text-text-3 hover:text-text">
            <X size={15} />
          </button>
        </div>

        {/* Env list */}
        <div className="px-2 py-2 space-y-0.5">
          {(environments || []).map((env, i) => {
            const isPickerOpen = pickerOpen === env.value;
            return (
              <div key={env.value}>
                {/* Main row — draggable, not draggable while picker is open */}
                <div
                  draggable={!isPickerOpen}
                  onDragStart={!isPickerOpen ? (e) => handleDragStart(e, i) : undefined}
                  onDragOver={(e) => handleDragOver(e, i)}
                  onDrop={(e) => handleDrop(e, i)}
                  onDragEnd={handleDragEnd}
                  className={[
                    "flex items-center gap-2 rounded px-2 py-2.5 transition-colors group",
                    dragOver === i && dragSrc !== i
                      ? "bg-accent/10 border border-accent/30"
                      : "hover:bg-surface-2 border border-transparent",
                    dragSrc === i ? "opacity-40" : "opacity-100",
                  ].join(" ")}
                >
                  {/* Grip handle */}
                  <GripVertical
                    size={14}
                    className="shrink-0 cursor-grab active:cursor-grabbing text-text-3 opacity-40 group-hover:opacity-100 transition-opacity"
                  />

                  {/* Color dot — click to toggle inline picker */}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setPickerOpen(isPickerOpen ? null : env.value);
                    }}
                    className={[
                      "h-4 w-4 shrink-0 rounded-full border-2 transition-transform hover:scale-125",
                      env.dot,
                      isPickerOpen ? "border-white/60 scale-110" : "border-transparent",
                    ].join(" ")}
                  />

                  {/* Label */}
                  <span className="flex-1 text-sm text-text">{env.label}</span>

                  {/* Default badge */}
                  {env.isDefault && (
                    <span className="shrink-0 text-[10px] text-text-3 border border-border rounded px-1.5 py-0.5">
                      built-in
                    </span>
                  )}

                  {/* Remove (custom only) */}
                  {!env.isDefault && (
                    <button
                      disabled={saving}
                      onClick={() => onRemove(env.value)}
                      className="rounded p-0.5 text-text-3 hover:text-red-400 disabled:opacity-30 opacity-0 group-hover:opacity-100 transition-opacity"
                    >
                      <X size={12} />
                    </button>
                  )}
                </div>

                {/* Inline color picker — expands below the row, no z-index issues */}
                {isPickerOpen && (
                  <div className="mx-2 mb-1 rounded-lg border border-border bg-surface-2 px-3 py-2.5">
                    <p className="mb-2 text-[10px] font-medium uppercase tracking-wide text-text-3">
                      Color
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {FULL_COLOR_PALETTE.map((swatch, idx) => (
                        <button
                          key={idx}
                          disabled={saving}
                          onClick={() => { onColorChange(env.value, idx); setPickerOpen(null); }}
                          className={[
                            "h-5 w-5 rounded-full border-2 transition-all hover:scale-125 disabled:opacity-40",
                            swatch.dot,
                            env.colorIndex === idx
                              ? "border-white/80 ring-1 ring-white/30 scale-110"
                              : "border-transparent",
                          ].join(" ")}
                        />
                      ))}
                    </div>
                    {env.isDefault && (
                      <button
                        disabled={saving}
                        onClick={() => { onColorChange(env.value, null); setPickerOpen(null); }}
                        className="mt-2 rounded border border-border bg-surface px-2 py-1 text-[10px] text-text-3 hover:text-text disabled:opacity-40 transition-colors"
                      >
                        Reset to default color
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Add custom env */}
        <div className="border-t border-border px-4 py-3">
          {adding ? (
            <div className="flex items-center gap-2">
              <input
                ref={inputRef}
                value={newLabel}
                onChange={(e) => setNewLabel(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleAdd();
                  if (e.key === "Escape") { setAdding(false); setNewLabel(""); }
                }}
                placeholder="Environment name…"
                className="flex-1 rounded border border-border bg-surface-2 px-2.5 py-1.5 text-xs text-text focus:border-accent focus:outline-none"
              />
              <button
                onClick={handleAdd}
                disabled={!newLabel.trim() || saving}
                className="rounded border border-accent bg-accent/10 px-2.5 py-1.5 text-xs text-accent-2 hover:bg-accent/20 disabled:opacity-40"
              >
                Add
              </button>
              <button
                onClick={() => { setAdding(false); setNewLabel(""); }}
                className="rounded p-1.5 text-text-3 hover:text-text"
              >
                <X size={13} />
              </button>
            </div>
          ) : (
            <button
              onClick={() => setAdding(true)}
              className="flex w-full items-center gap-1.5 rounded border border-dashed border-border px-3 py-2 text-xs text-text-3 hover:border-accent/50 hover:text-accent-2 transition-colors"
            >
              <Plus size={12} />
              Add custom environment
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Main page ────────────────────────────────────────────────────────────────
export default function ProjectsPage() {
  const nav = useNavigate();
  const { data, loading, error, refetch } = useAPI(
    () => projectAnalysisAPI.listProjects(),
    [],
  );
  const { hasPermission, orgContext } = usePermissionContext();
  const orgId   = orgContext?.orgId;
  const canWrite = hasPermission("projects:write");

  const {
    environments,
    saving: savingEnvs,
    addEnvironment,
    removeEnvironment,
    reorderEnvironments,
    updateEnvironmentColor,
  } = useEnvironments(orgId);

  const [manageEnvsOpen, setManageEnvsOpen] = useState(false);

  const [search,       setSearch]       = useState("");
  const [view,         setView]         = useState(
    () => (typeof localStorage !== "undefined" && localStorage.getItem(VIEW_PREF_KEY)) || "grid",
  );
  const [sortKey,      setSortKey]      = useState(
    () => (typeof localStorage !== "undefined" && localStorage.getItem(SORT_PREF_KEY)) || "updated",
  );
  const [statusFilter, setStatusFilter] = useState("all");
  const [envFilter,    setEnvFilter]    = useState(null); // null = all envs
  const [collapsedEnvs, setCollapsedEnvs] = useState(() => {
    try {
      const saved = typeof localStorage !== "undefined" && localStorage.getItem(COLL_PREF_KEY);
      return new Set(saved ? JSON.parse(saved) : []);
    } catch { return new Set(); }
  });
  const [renameToast,  setRenameToast]  = useState(null);

  function setSort(key) {
    setSortKey(key);
    localStorage.setItem(SORT_PREF_KEY, key);
  }

  function setViewPref(v) {
    setView(v);
    localStorage.setItem(VIEW_PREF_KEY, v);
  }

  function toggleEnvCollapse(envValue) {
    setCollapsedEnvs((prev) => {
      const next = new Set(prev);
      if (next.has(envValue)) next.delete(envValue); else next.add(envValue);
      localStorage.setItem(COLL_PREF_KEY, JSON.stringify([...next]));
      return next;
    });
  }

  async function handleRename(projectId, newName) {
    try {
      await projectAnalysisAPI.updateProject(projectId, { name: newName });
      refetch();
      setRenameToast({ type: "success", msg: `Renamed to "${newName}"` });
    } catch (err) {
      setRenameToast({ type: "error", msg: err.message || "Failed to rename project" });
    } finally {
      setTimeout(() => setRenameToast(null), 3000);
    }
  }

  async function handleArchive(projectId, targetStatus = "archived") {
    try {
      await projectAnalysisAPI.updateProject(projectId, { status: targetStatus });
      refetch();
      showToast(targetStatus === "archived" ? "Project archived" : "Project restored", "success");
    } catch (err) {
      showToast(err.message || "Failed to update project", "error");
    }
  }

  // ── Polling ────────────────────────────────────────────────────────────────
  const pollingRef           = useRef(null);
  const pollingInFlightRef   = useRef(false);
  const pollingErrorStreakRef = useRef(0);
  const MAX_POLL_ERRORS = 3;

  const stopPolling = useCallback(() => {
    if (pollingRef.current) { clearInterval(pollingRef.current); pollingRef.current = null; }
    pollingInFlightRef.current   = false;
    pollingErrorStreakRef.current = 0;
  }, []);

  // Refetch when the user switches back to this browser tab — catches the case
  // where analysis was started from inside a project and the list still shows stale data.
  useEffect(() => {
    function onVisible() {
      if (document.visibilityState === "visible") {
        refetch({ silent: true, clearError: false });
      }
    }
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refetch]);

  useEffect(() => {
    const projects = data?.projects || data || [];
    const hasInProgress = projects.some((p) => Boolean(p?.any_in_progress));
    if (!hasInProgress) { stopPolling(); return; }
    stopPolling();
    pollingRef.current = setInterval(async () => {
      if (pollingInFlightRef.current) return;
      pollingInFlightRef.current = true;
      try {
        const res = await refetch({ silent: true, clearError: false });
        if (res == null) pollingErrorStreakRef.current++;
        else             pollingErrorStreakRef.current = 0;
        if (pollingErrorStreakRef.current >= MAX_POLL_ERRORS) stopPolling();
      } finally { pollingInFlightRef.current = false; }
    }, 5000);
    return stopPolling;
  }, [data, refetch, stopPolling]);

  // ── Derived data ───────────────────────────────────────────────────────────
  const allProjects   = data?.projects || data || [];

  const draftProjects = useMemo(() => allProjects.filter((p) => p.status === "draft"), [allProjects]);

  // Build a value→label lookup from the enriched env list
  const envLabelMap = useMemo(() => {
    const map = {};
    (environments || []).forEach((e) => { map[e.value] = e.label; });
    return map;
  }, [environments]);

  const filtered = useMemo(() => {
    let list = allProjects.filter((p) => p.status !== "draft");
    if (statusFilter !== "all") list = list.filter((p) => (p.status || "active") === statusFilter);
    if (envFilter) {
      if (envFilter === "__none__") list = list.filter((p) => !p.environment);
      else list = list.filter((p) => p.environment === envFilter);
    }
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(
        (p) =>
          (p.name || "").toLowerCase().includes(q) ||
          (p.slug || "").toLowerCase().includes(q) ||
          (p.description || "").toLowerCase().includes(q),
      );
    }
    return sortProjects(list, sortKey);
  }, [allProjects, search, statusFilter, envFilter, sortKey]);

  // Stable env index — order set by the org's environments array (server-authoritative)
  const envOrderIndex = useMemo(() => {
    const idx = {};
    (environments || []).forEach((e, i) => { idx[e.value] = i; });
    return idx;
  }, [environments]);

  const envSortFn = useCallback(
    (a, b) => {
      if (a === "__none__") return 1;
      if (b === "__none__") return -1;
      const ai = envOrderIndex[a] ?? 9999;
      const bi = envOrderIndex[b] ?? 9999;
      if (ai !== bi) return ai - bi;
      return (envLabelMap[a] || a).localeCompare(envLabelMap[b] || b);
    },
    [envOrderIndex, envLabelMap],
  );

  // Group the filtered list by environment value
  const envGroups = useMemo(() => {
    const map = {};
    for (const p of filtered) {
      const key = p.environment || "__none__";
      if (!map[key]) map[key] = [];
      map[key].push(p);
    }
    const keys = Object.keys(map).sort(envSortFn);
    return keys.map((key) => ({
      envValue: key,
      envLabel: key === "__none__" ? null : (envLabelMap[key] || key),
      projects: map[key],
    }));
  }, [filtered, envLabelMap, envSortFn]);

  // Environment filter pill options (only envs that actually appear in current non-draft projects)
  const availableEnvPills = useMemo(() => {
    const nonDraft = allProjects.filter((p) => p.status !== "draft");
    const envSet   = new Set(nonDraft.map((p) => p.environment || "__none__"));
    return [...envSet]
      .sort(envSortFn)
      .map((v) => ({
        value: v,
        label: v === "__none__" ? "No Env" : (envLabelMap[v] || v),
      }));
  }, [allProjects, envLabelMap, envSortFn]);

  const counts = useMemo(() => {
    const nonDraft = allProjects.filter((p) => p.status !== "draft");
    const c = { all: nonDraft.length, active: 0, archived: 0 };
    nonDraft.forEach((p) => {
      const s = p.status || "active";
      if (c[s] !== undefined) c[s]++;
    });
    return c;
  }, [allProjects]);

  const isInitialLoading = loading && !data;

  return (
    <div className="space-y-6">
      {renameToast && (
        <div className={`fixed bottom-4 right-4 z-50 rounded-md border px-4 py-3 text-sm shadow-lg ${
          renameToast.type === "success"
            ? "border-emerald/30 bg-emerald/10 text-emerald"
            : "border-rose/30 bg-rose/10 text-rose"
        }`}>
          {renameToast.msg}
        </div>
      )}

      {isInitialLoading ? <ProjectsInitialSkeleton /> : (
        <BoneYardSkeleton name="projects-list" loading={loading} fixture={<ProjectsInitialSkeleton />}>
          {error ? (
            <div className="py-12 text-center text-sm text-rose">{error}</div>
          ) : !Array.isArray(allProjects) || allProjects.length === 0 ? (
            <EmptyState
              icon={FolderOpen}
              title="No projects yet"
              message="Create your first project to start analyzing code and managing repositories."
              actionLabel={canWrite ? "Create Project" : undefined}
              onAction={canWrite ? () => nav("/projects/new") : undefined}
            />
          ) : (
            <div className="space-y-4">

              {/* ── Toolbar row 1: search + status + view + new ── */}
              <div className="flex flex-wrap items-center gap-3">
                {/* Search */}
                <div className="relative flex-1 min-w-[200px] max-w-sm">
                  <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-3" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search projects..."
                    className="w-full rounded-md border border-border bg-bg py-2 pl-9 pr-8 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                  />
                  {search && (
                    <button onClick={() => setSearch("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-text-3 hover:text-text">
                      <X size={14} />
                    </button>
                  )}
                </div>

                {/* Status filter */}
                <div className="flex items-center rounded-md border border-border bg-bg p-0.5">
                  {[{ key: "all", label: "All" }, { key: "active", label: "Active" }, { key: "archived", label: "Archived" }].map(({ key, label }) => (
                    <button
                      key={key}
                      onClick={() => setStatusFilter(key)}
                      className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                        statusFilter === key ? "bg-surface-2 text-text shadow-sm" : "text-text-3 hover:text-text-2"
                      }`}
                    >
                      {label}
                      {counts[key] > 0 && <span className="ml-1.5 text-text-3">{counts[key]}</span>}
                    </button>
                  ))}
                </div>

                {/* Sort + view toggle + new project */}
                <div className="flex items-center gap-2 ml-auto">
                  <SortDropdown value={sortKey} onChange={setSort} />

                  <div className="flex items-center rounded-md border border-border bg-bg p-0.5">
                    <button
                      onClick={() => setViewPref("grid")}
                      className={`rounded-md p-1.5 transition-colors ${view === "grid" ? "bg-surface-2 text-text shadow-sm" : "text-text-3 hover:text-text-2"}`}
                      title="Grid view"
                    >
                      <LayoutGrid size={14} />
                    </button>
                    <button
                      onClick={() => setViewPref("list")}
                      className={`rounded-md p-1.5 transition-colors ${view === "list" ? "bg-surface-2 text-text shadow-sm" : "text-text-3 hover:text-text-2"}`}
                      title="List view"
                    >
                      <List size={14} />
                    </button>
                  </div>

                  {canWrite && (
                    <Button onClick={() => nav("/projects/new")}>
                      <Plus size={14} /> New Project
                    </Button>
                  )}
                </div>
              </div>

              {/* ── Environment filter pills + manage button ── */}
              {availableEnvPills.length > 1 && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => setEnvFilter(null)}
                    className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                      envFilter === null
                        ? "border-accent bg-accent/10 text-accent-2"
                        : "border-border bg-surface-2 text-text-3 hover:text-text"
                    }`}
                  >
                    All Environments
                  </button>
                  {availableEnvPills.map(({ value, label }) => (
                    <button
                      key={value}
                      onClick={() => setEnvFilter(envFilter === value ? null : value)}
                      className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                        envFilter === value
                          ? "border-accent bg-accent/10 text-accent-2"
                          : "border-border bg-surface-2 text-text-3 hover:text-text"
                      }`}
                    >
                      {value !== "__none__" && <Tag size={9} />}
                      {label}
                    </button>
                  ))}
                  {/* Manage environments — only for editors */}
                  {canWrite && (
                    <button
                      onClick={() => setManageEnvsOpen(true)}
                      className="ml-1 flex items-center gap-1 rounded border border-border bg-surface-2 px-2 py-1 text-[11px] text-text-3 hover:text-text hover:border-accent/50 transition-colors"
                      title="Manage environments"
                    >
                      <ArrowUpDown size={10} />
                      Manage
                    </button>
                  )}
                </div>
              )}

              {search && (
                <p className="text-xs text-text-3">
                  {filtered.length} project{filtered.length !== 1 ? "s" : ""} matching "{search}"
                </p>
              )}

              {/* ── Draft banner ── */}
              {draftProjects.length > 0 && (
                <div className="rounded-lg border border-dashed border-accent/30 bg-accent/5 p-4 space-y-2">
                  <p className="text-xs font-semibold text-text-2 uppercase tracking-wider">
                    In Progress ({draftProjects.length})
                  </p>
                  <div className={view === "grid" ? "grid gap-3 sm:grid-cols-2 lg:grid-cols-3" : "space-y-2"}>
                    {draftProjects.map((p) => (
                      <ProjectCard
                        key={p.id}
                        project={p}
                        view={view}
                        isAnalyzing={false}
                        envLabel={null}
                        canWrite={canWrite}
                        onRename={handleRename}
                      />
                    ))}
                  </div>
                </div>
              )}

              {/* ── Main project list, grouped by environment ── */}
              {filtered.length === 0 && draftProjects.length === 0 ? (
                <div className="rounded-lg border border-dashed border-border py-12 text-center">
                  <Search size={24} className="mx-auto mb-2 text-text-3" />
                  <p className="text-sm text-text-3">No projects match your filters.</p>
                  <button
                    onClick={() => { setSearch(""); setStatusFilter("all"); setEnvFilter(null); }}
                    className="mt-2 text-xs text-accent-2 hover:text-accent"
                  >
                    Clear filters
                  </button>
                </div>
              ) : filtered.length > 0 && (
                // When there's only one group and it has no env, skip the section header for cleaner look
                envGroups.length === 1 && envGroups[0].envValue === "__none__" ? (
                  view === "grid" ? (
                    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                      {envGroups[0].projects.map((p) => (
                        <ProjectCard key={p.id} project={p} view="grid" isAnalyzing={p.any_in_progress} envLabel={null} canWrite={canWrite} onRename={handleRename} onArchive={handleArchive} />
                      ))}
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {envGroups[0].projects.map((p) => (
                        <ProjectCard key={p.id} project={p} view="list" isAnalyzing={p.any_in_progress} envLabel={null} canWrite={canWrite} onRename={handleRename} onArchive={handleArchive} />
                      ))}
                    </div>
                  )
                ) : (
                  <div className="space-y-5">
                    {envGroups.map(({ envValue, envLabel, projects: gProjects }) => (
                      <EnvSection
                        key={envValue}
                        envValue={envValue}
                        envLabel={envLabel}
                        projects={gProjects}
                        view={view}
                        isCollapsed={collapsedEnvs.has(envValue)}
                        onToggle={toggleEnvCollapse}
                        canWrite={canWrite}
                        onRename={handleRename}
                        onArchive={handleArchive}
                      />
                    ))}
                  </div>
                )
              )}

            </div>
          )}
        </BoneYardSkeleton>
      )}

      {/* Manage environments modal */}
      <ManageEnvironmentsModal
        open={manageEnvsOpen}
        onClose={() => setManageEnvsOpen(false)}
        environments={environments || []}
        saving={savingEnvs}
        onAdd={addEnvironment}
        onRemove={removeEnvironment}
        onReorder={reorderEnvironments}
        onColorChange={updateEnvironmentColor}
      />
    </div>
  );
}
