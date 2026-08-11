import React, { useState, useMemo, useEffect, useRef } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { projectAnalysisAPI, pluginAPI } from "../services/api.js";
import { useAPI } from "../hooks/useAPI.js";
import { useEnvironments } from "../hooks/useEnvironments.js";
import { showToast } from "../components/Toast.jsx";
import { Button, FileUpload, RepoGroupedList } from "../components/ui/index.js";
import { Skeleton } from "../components/Skeleton.jsx";
import { ConfirmDialog } from "../components/ui/index.js";
import { isPluginConnected } from "../utils/pluginConnection.js";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  FolderOpen,
  GitBranch,
  Plus,
  Upload,
  Rocket,
  FileText,
  Trash2,
  X,
} from "lucide-react";

const STEPS = [
  { id: "info", label: "Project Info", icon: FolderOpen },
  { id: "repos", label: "Link Repos", icon: GitBranch },
  { id: "docs", label: "Upload Docs", icon: Upload },
  { id: "summary", label: "Summary", icon: Rocket },
];

function StepIndicator({ steps, currentIdx }) {
  return (
    <div className="flex items-center gap-0 mb-8">
      {steps.map((s, i) => {
        const Icon = s.icon;
        const done = i < currentIdx;
        const active = i === currentIdx;
        return (
          <React.Fragment key={s.id}>
            {i > 0 && (
              <div className={`h-px flex-1 ${done ? "bg-accent" : "bg-border"}`} />
            )}
            <div className="flex flex-col items-center gap-1.5">
              <div
                className={`flex h-10 w-10 items-center justify-center rounded-full text-xs font-bold transition-colors ${
                  done
                    ? "bg-accent text-white"
                    : active
                      ? "bg-accent/20 text-accent-2 ring-2 ring-accent/40"
                      : "bg-surface-2 text-text-3"
                }`}
              >
                {done ? <Check size={16} /> : <Icon size={16} />}
              </div>
              <span
                className={`text-[10px] font-medium ${
                  done ? "text-accent-2" : active ? "text-text" : "text-text-3"
                }`}
              >
                {s.label}
              </span>
            </div>
          </React.Fragment>
        );
      })}
    </div>
  );
}

export default function ProjectOnboardingPage() {
  const nav = useNavigate();
  const [searchParams] = useSearchParams();
  const resumeId = searchParams.get("resume") ? Number(searchParams.get("resume")) : null;

  const { orgContext } = usePermissionContext();
  const orgId = orgContext?.orgId;
  const {
    environments: allEnvs,
    saving: envsSaving,
    addEnvironment,
    removeEnvironment,
  } = useEnvironments(orgId);

  const [stepIdx, setStepIdx] = useState(0);
  const [form, setForm] = useState({ name: "", description: "", environment: "" });
  // UI state for custom-env add input in the picker
  const [addingEnv, setAddingEnv] = useState(false);
  const [newEnvLabel, setNewEnvLabel] = useState("");
  const newEnvInputRef = useRef(null);
  useEffect(() => { if (addingEnv) newEnvInputRef.current?.focus(); }, [addingEnv]);
  const [projectId, setProjectId] = useState(resumeId || null);
  const [selectedRepos, setSelectedRepos] = useState([]);
  const [docs, setDocs] = useState([]);
  const [saving, setSaving] = useState(false);
  const [repoSearch, setRepoSearch] = useState("");
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [resumeLoading, setResumeLoading] = useState(!!resumeId);

  // When resuming a draft project, load its data and determine the starting step
  useEffect(() => {
    if (!resumeId) return;
    let cancelled = false;
    async function loadDraft() {
      setResumeLoading(true);
      try {
        const proj = await projectAnalysisAPI.getProject(resumeId);
        if (cancelled) return;
        setForm({ name: proj.name || "", description: proj.description || "", environment: proj.environment || "" });
        const repoCount = proj.repo_count || 0;
        const configCount = proj.runtime_config_count || 0;
        if (repoCount === 0) {
          setStepIdx(1);
        } else if (configCount === 0) {
          setStepIdx(2);
        } else {
          setStepIdx(3);
        }
      } catch {
        if (!cancelled) {
          showToast("Could not load draft project", "error");
          nav("/projects/new");
        }
      } finally {
        if (!cancelled) setResumeLoading(false);
      }
    }
    loadDraft();
    return () => { cancelled = true; };
  }, [resumeId]); // eslint-disable-line react-hooks/exhaustive-deps

  const { data: plugins } = useAPI(() => pluginAPI.list(), []);
  const vcsPlugins = (plugins?.plugins || plugins || []).filter(
    (p) => p.category === "version_control" && isPluginConnected(p),
  );
  const firstVcs = vcsPlugins[0]?.id;
  const { data: reposData, loading: reposLoading } = useAPI(
    () => (firstVcs ? pluginAPI.listRepos(firstVcs) : Promise.resolve(null)),
    [firstVcs],
  );
  const repos = reposData?.repositories || reposData || [];

  function autoSlug(name) {
    return name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 80);
  }

  async function handleCancelDraft() {
    if (!projectId) { nav("/projects"); return; }
    setCancelling(true);
    try {
      await projectAnalysisAPI.deleteProject(projectId);
      showToast("Draft project discarded", "success");
      nav("/projects");
    } catch {
      showToast("Could not discard draft. You can delete it from the projects page.", "warning");
      nav("/projects");
    } finally {
      setCancelling(false);
      setCancelOpen(false);
    }
  }

  async function handleCreateProject() {
    setSaving(true);
    try {
      const res = await projectAnalysisAPI.createProject({
        name: form.name,
        slug: autoSlug(form.name),
        description: form.description,
        environment: form.environment || undefined,
        draft: true,
      });
      const id = res?.id || res?.project?.id;
      setProjectId(id);
      setStepIdx(1);
    } catch (err) {
      showToast(err.message || "Failed to create project", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleLinkRepos() {
    if (!projectId || selectedRepos.length === 0) return;
    setSaving(true);
    try {
      const payload = selectedRepos.map((r) => ({
        id: r.id,
        external_id: r.id,
        full_name: r.full_name || r.name,
        name: r.name,
        owner: r.owner,
        provider: r.provider || firstVcs || "github",
        private: r.private,
        default_branch: r._selectedBranch || r.default_branch || "main",
        installation_id: r.installation_id,
      }));
      await projectAnalysisAPI.upsertRepos(projectId, payload);
      showToast(`${selectedRepos.length} repo(s) linked`, "success");
      setStepIdx(2);
    } catch (err) {
      showToast(err.message || "Failed to link repos", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleUploadDocs() {
    if (!projectId || docs.length === 0) {
      setStepIdx(3);
      return;
    }
    setSaving(true);
    try {
      for (const file of docs) {
        await projectAnalysisAPI.uploadRuntimeConfig(projectId, file);
      }
      showToast(`${docs.length} file(s) uploaded`, "success");
    } catch (err) {
      showToast(err.message || "Some uploads failed", "warning");
    } finally {
      setSaving(false);
      setStepIdx(3);
    }
  }

  async function handleFinish(runAnalysis = false) {
    // Activate the project — transition from draft to active
    if (projectId) {
      try {
        await projectAnalysisAPI.updateProject(projectId, { status: "active" });
      } catch {
        // Non-fatal — project may already be active (e.g. resumed)
      }
    }

    if (runAnalysis && projectId) {
      try {
        await projectAnalysisAPI.run(projectId);
        // Set the session flag BEFORE navigating so ProjectDetailPage picks it up on mount
        sessionStorage.setItem(`ct_analysis_${projectId}`, "running");
        showToast("Project created and analysis started!", "success");
        nav(`/projects/${projectId}`, { replace: true });
      } catch (err) {
        // Don't navigate away — let the user retry from here or see the error
        showToast(
          err?.message || "Analysis could not be started. Please retry from the project page.",
          "error",
        );
        return;
      }
    } else {
      showToast("Project created successfully!", "success");
      nav(`/projects/${projectId || ""}`, { replace: true });
    }
  }

  function toggleRepo(repo) {
    const key = repo.full_name || repo.name;
    setSelectedRepos((prev) => {
      const exists = prev.find((r) => (r.full_name || r.name) === key);
      if (exists) return prev.filter((r) => (r.full_name || r.name) !== key);
      return [...prev, { ...repo, _selectedBranch: repo.default_branch || "main" }];
    });
  }

  function updateRepoBranch(repoKey, branch) {
    setSelectedRepos((prev) =>
      prev.map((r) =>
        (r.full_name || r.name) === repoKey ? { ...r, _selectedBranch: branch } : r,
      ),
    );
  }

  function isSelected(repo) {
    const key = repo.full_name || repo.name;
    return !!selectedRepos.find((r) => (r.full_name || r.name) === key);
  }

  const canProceedStep0 = form.name.trim().length >= 2;
  const isResuming = !!resumeId;

  if (resumeLoading) {
    return (
      <div className="flex items-center justify-center py-20 text-text-3 text-sm">
        Loading draft project…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <button
          onClick={() => {
            if (projectId) {
              setCancelOpen(true);
            } else {
              nav("/projects");
            }
          }}
          className="inline-flex items-center gap-1.5 text-sm text-text-2 hover:text-text"
        >
          <ArrowLeft size={16} /> Back to Projects
        </button>
        {projectId && (
          <button
            onClick={() => setCancelOpen(true)}
            className="inline-flex items-center gap-1.5 text-xs text-rose/70 hover:text-rose"
          >
            <Trash2 size={13} /> Discard Draft
          </button>
        )}
      </div>

      <ConfirmDialog
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        onConfirm={handleCancelDraft}
        title="Discard this project?"
        message="The draft project and any linked repositories will be removed. This cannot be undone."
        confirmLabel="Discard"
        danger
        loading={cancelling}
      />

      <div className="mx-auto max-w-2xl">
        <h2 className="font-display text-xl font-bold text-text mb-1">
          {isResuming ? "Continue Project Setup" : "Create a New Project"}
        </h2>
        <p className="text-sm text-text-3 mb-6">
          {isResuming
            ? `Resume setup for "${form.name}". Pick up right where you left off.`
            : "Set up a project to organize repositories, documents, and run security analysis."}
        </p>
        <StepIndicator steps={STEPS} currentIdx={stepIdx} />

        {/* ======== Step 1: Project Info ======== */}
        {stepIdx === 0 && (
          <div className="space-y-5 rounded-lg border border-border bg-surface p-6">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Project name <span className="text-rose">*</span>
              </label>
              <input
                autoFocus
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g. Payment Service"
                className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
              />
              {form.name.trim() && (
                <p className="mt-1.5 text-xs text-text-3">
                  Slug: <span className="font-mono text-text-2">{autoSlug(form.name)}</span>
                </p>
              )}
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Description
              </label>
              <textarea
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                rows={3}
                placeholder="Brief overview of what this project covers..."
                className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
              />
            </div>

            {/* Environment identifier */}
            <div>
              <label className="mb-2 block text-sm font-medium text-text">
                Environment
                <span className="ml-1.5 text-xs font-normal text-text-3">(optional)</span>
              </label>
              <div className="flex flex-wrap gap-2">
                {(allEnvs || []).map((opt) => (
                  <div key={opt.value} className="inline-flex items-center gap-0.5">
                    <button
                      type="button"
                      onClick={() =>
                        setForm((f) => ({
                          ...f,
                          environment: f.environment === opt.value ? "" : opt.value,
                        }))
                      }
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                        form.environment === opt.value
                          ? opt.cls
                          : "border-border bg-surface-2 text-text-3 hover:border-border hover:text-text"
                      }`}
                    >
                      {opt.label}
                    </button>
                    {!opt.isDefault && (
                      <button
                        type="button"
                        onClick={async () => {
                          if (form.environment === opt.value) setForm((f) => ({ ...f, environment: "" }));
                          await removeEnvironment(opt.value);
                        }}
                        disabled={envsSaving}
                        className="rounded-full p-0.5 text-text-3 hover:text-rose transition-colors"
                        title={`Remove "${opt.label}"`}
                      >
                        <X size={10} />
                      </button>
                    )}
                  </div>
                ))}
                {/* Add custom environment */}
                {addingEnv ? (
                  <div className="inline-flex items-center gap-1 rounded-full border border-accent/40 bg-surface-2 pl-3 pr-1 py-0.5">
                    <input
                      ref={newEnvInputRef}
                      value={newEnvLabel}
                      onChange={(e) => setNewEnvLabel(e.target.value)}
                      onKeyDown={async (e) => {
                        if (e.key === "Enter") {
                          if (newEnvLabel.trim()) await addEnvironment(newEnvLabel);
                          setNewEnvLabel(""); setAddingEnv(false);
                        }
                        if (e.key === "Escape") { setNewEnvLabel(""); setAddingEnv(false); }
                      }}
                      placeholder="e.g. QA, Preview…"
                      className="w-28 bg-transparent text-xs text-text placeholder:text-text-3 outline-none"
                    />
                    <button
                      type="button"
                      onClick={async () => {
                        if (newEnvLabel.trim()) await addEnvironment(newEnvLabel);
                        setNewEnvLabel(""); setAddingEnv(false);
                      }}
                      disabled={envsSaving || !newEnvLabel.trim()}
                      className="rounded-full p-0.5 text-accent-2 hover:bg-accent/10 disabled:opacity-40"
                    >
                      <Check size={11} />
                    </button>
                    <button
                      type="button"
                      onClick={() => { setNewEnvLabel(""); setAddingEnv(false); }}
                      className="rounded-full p-0.5 text-text-3 hover:bg-surface-3"
                    >
                      <X size={11} />
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setAddingEnv(true)}
                    className="inline-flex items-center gap-1 rounded-full border border-dashed border-border px-3 py-1 text-xs text-text-3 hover:border-accent/40 hover:text-text transition-colors"
                  >
                    <Plus size={10} /> Add custom
                  </button>
                )}
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <Button
                onClick={handleCreateProject}
                loading={saving}
                disabled={!canProceedStep0}
              >
                Continue <ArrowRight size={14} />
              </Button>
            </div>
          </div>
        )}

        {/* ======== Step 2: Link Repos ======== */}
        {stepIdx === 1 && (
          <div className="space-y-5 rounded-lg border border-border bg-surface p-6">
            <div>
              <h3 className="text-sm font-semibold text-text mb-1">
                Link Repositories <span className="text-rose">*</span>
              </h3>
              <p className="text-xs text-text-3">
                Select at least one repository and choose the default branch for
                baseline analysis.
              </p>
            </div>

            <RepoGroupedList
              repos={repos}
              loading={reposLoading}
              selectedKeys={new Set(selectedRepos.map((r) => r.full_name || r.name))}
              onToggle={toggleRepo}
              searchValue={repoSearch}
              onSearchChange={setRepoSearch}
              fallbackProvider={firstVcs}
              emptyNode={
                <div className="rounded-md border border-dashed border-border bg-bg/50 py-10 text-center">
                  <GitBranch size={24} className="mx-auto mb-2 text-text-3" />
                  <p className="text-sm text-text-3">
                    {vcsPlugins.length === 0
                      ? "No VCS plugins connected. Connect GitHub or Azure DevOps in Settings first."
                      : "No repositories found from your connected plugins."}
                  </p>
                </div>
              }
            />

            {/* Selected repos summary with branch picker */}
            {selectedRepos.length > 0 && (
              <div className="space-y-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-text-3">
                  Selected ({selectedRepos.length})
                </h4>
                <div className="space-y-1.5 rounded-md border border-accent/20 bg-accent/5 p-3">
                  {selectedRepos.map((r) => {
                    const key = r.full_name || r.name;
                    return (
                      <div
                        key={key}
                        className="flex items-center gap-3 rounded-md bg-surface px-3 py-2"
                      >
                        <GitBranch size={14} className="shrink-0 text-accent-2" />
                        <span className="flex-1 truncate font-mono text-xs text-text">
                          {key}
                        </span>
                        <div className="flex items-center gap-2">
                          <label className="text-[10px] text-text-3 whitespace-nowrap">
                            Branch:
                          </label>
                          <input
                            value={r._selectedBranch || r.default_branch || "main"}
                            onChange={(e) => updateRepoBranch(key, e.target.value)}
                            className="w-24 rounded border border-border bg-bg px-2 py-1 font-mono text-[11px] text-text outline-none focus:border-accent"
                          />
                        </div>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            toggleRepo(r);
                          }}
                          className="shrink-0 rounded p-1 text-text-3 hover:text-rose"
                        >
                          <X size={12} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between pt-2">
              <p className="text-xs text-text-3">
                {selectedRepos.length === 0 ? (
                  <span className="text-rose">At least one repository is required</span>
                ) : (
                  `${selectedRepos.length} repo(s) selected`
                )}
              </p>
              <Button
                onClick={handleLinkRepos}
                loading={saving}
                disabled={selectedRepos.length === 0}
              >
                Link & Continue <ArrowRight size={14} />
              </Button>
            </div>
          </div>
        )}

        {/* ======== Step 3: Upload Docs ======== */}
        {stepIdx === 2 && (
          <div className="space-y-5 rounded-lg border border-border bg-surface p-6">
            <div>
              <h3 className="text-sm font-semibold text-text mb-1">
                Upload Project Documents
              </h3>
              <p className="text-xs text-text-3">
                Upload PRDs, requirements, architecture docs, Figma exports, runtime
                configs, or any documentation the AI engine should reference during
                analysis. You can also add documents later.
              </p>
            </div>
            <FileUpload
              accept=".md,.txt,.pdf,.json,.yaml,.yml,.toml,.xml,.doc,.docx"
              multiple
              maxSizeMB={25}
              label="Project documents"
              hint="Drag and drop — PRDs, requirements, architecture docs, runtime configs"
              onFilesSelected={setDocs}
            />
            {docs.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {docs.map((f, i) => (
                  <span
                    key={i}
                    className="inline-flex items-center gap-1.5 rounded-full border border-border bg-bg px-3 py-1 text-xs text-text-2"
                  >
                    <FileText size={10} /> {f.name}
                    <span className="text-text-3">
                      ({(f.size / 1024).toFixed(0)} KB)
                    </span>
                  </span>
                ))}
              </div>
            )}
            <div className="flex justify-between pt-2">
              <Button variant="ghost" onClick={() => setStepIdx(3)}>
                Skip for now
              </Button>
              <Button onClick={handleUploadDocs} loading={saving}>
                {docs.length > 0 ? `Upload ${docs.length} file(s)` : "Continue"}{" "}
                <ArrowRight size={14} />
              </Button>
            </div>
          </div>
        )}

        {/* ======== Step 4: Summary ======== */}
        {stepIdx === 3 && (
          <div className="space-y-6 rounded-lg border border-border bg-surface p-6">
            <div className="text-center">
              <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-full bg-emerald/10 text-emerald">
                <Check size={28} />
              </div>
              <h3 className="font-display text-lg font-bold text-text">
                Project Ready!
              </h3>
              <p className="mt-1 text-sm text-text-2">
                <strong>{form.name}</strong> has been set up successfully.
              </p>
            </div>

            <div className="rounded-md border border-border bg-bg p-4 space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-text-3">Project</span>
                <span className="font-medium text-text">{form.name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-3">Repositories</span>
                <span className="text-text">{selectedRepos.length} linked</span>
              </div>
              {selectedRepos.length > 0 && (
                <div className="space-y-1 pl-4 border-l-2 border-border">
                  {selectedRepos.map((r) => (
                    <div
                      key={r.full_name || r.name}
                      className="flex items-center justify-between text-xs"
                    >
                      <span className="font-mono text-text-2 truncate">
                        {r.full_name || r.name}
                      </span>
                      <span className="shrink-0 rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-text-3">
                        {r._selectedBranch || r.default_branch || "main"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-text-3">Documents</span>
                <span className="text-text">
                  {docs.length > 0 ? `${docs.length} uploaded` : "None"}
                </span>
              </div>
            </div>

            <div className="flex justify-center gap-3 pt-2">
              <Button variant="secondary" onClick={() => handleFinish(false)}>
                Go to Project
              </Button>
              <Button onClick={() => handleFinish(true)}>
                <Rocket size={14} /> Run First Analysis
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
