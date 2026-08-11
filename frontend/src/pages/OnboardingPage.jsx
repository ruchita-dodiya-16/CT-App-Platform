import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { organizationsAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import { FileUpload } from "../components/ui/index.js";
import { UserPlus, Building2, ArrowRight, CheckCircle, Upload, ArrowLeft, Loader2 } from "lucide-react";
import LimboHeader from "../components/LimboHeader.jsx";
const logoUrl = "/ct_logo_icon.svg";

const POLL_INTERVAL_MS = 3000;

export default function OnboardingPage() {
  const nav = useNavigate();
  const { user, switchOrganization } = useAuth();
  const orgId = user?.orgId;
  const [step, setStep] = useState("choose"); // choose | join | create | docs | done
  const [token, setToken] = useState("");
  const [invitation, setInvitation] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [orgDocs, setOrgDocs] = useState([]);
  const [uploadedDocs, setUploadedDocs] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [processingTaskId, setProcessingTaskId] = useState(null);
  const [createForm, setCreateForm] = useState({ name: "", slug: "", description: "" });
  const pollRef = useRef(null);

  const unprocessedCount = uploadedDocs.filter((doc) => !doc.is_processed).length;

  useEffect(() => {
    if (step !== "docs" || !orgId) return;
    organizationsAPI
      .listDocuments(orgId)
      .then((data) => setUploadedDocs(data?.documents || data || []))
      .catch(() => {});
  }, [step, orgId]);

  useEffect(() => {
    if (user?.orgId && step !== "docs" && step !== "done") {
      nav("/dashboard", { replace: true });
    }
  }, [nav, step, user?.orgId]);

  // Stop polling on unmount
  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current); }, []);

  function startPolling(taskId) {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const status = await organizationsAPI.getProcessingStatus(orgId, taskId);
        if (status.state === "SUCCESS") {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setProcessing(false);
          setProcessingTaskId(null);
          showToast(
            `Processing complete — ${status.processed_count ?? 0} document(s), ${status.rule_count ?? 0} rule(s) generated`,
            "success"
          );
          const data = await organizationsAPI.listDocuments(orgId);
          setUploadedDocs(data?.documents || data || []);
        } else if (status.state === "FAILURE") {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setProcessing(false);
          setProcessingTaskId(null);
          showToast(status.error || "Document processing failed", "error");
        }
      } catch {
        // Transient error — keep polling
      }
    }, POLL_INTERVAL_MS);
  }

  if (user?.orgId && step !== "docs" && step !== "done") {
    return null;
  }

  /** Extract the raw token whether the user pasted the full invite URL or just the token. */
  function parseToken(raw) {
    const trimmed = raw.trim();
    // Match /invitations/<token>/accept anywhere in the string (full URL or path)
    const match = trimmed.match(/\/invitations\/([^/?#]+)\/accept/);
    return match ? match[1] : trimmed;
  }

  async function handlePreview() {
    if (!token.trim()) return;
    setError("");
    setLoading(true);
    try {
      const data = await organizationsAPI.getInvitation(parseToken(token));
      setInvitation(data);
    } catch (err) {
      setError(err.message || "Invalid or expired invitation link / token");
    } finally {
      setLoading(false);
    }
  }

  async function handleAccept() {
    setError("");
    setLoading(true);
    try {
      await organizationsAPI.acceptInvitation(parseToken(token));
      const orgSlug = invitation?.organization?.slug || invitation?.org_slug;
      if (orgSlug) {
        await switchOrganization(orgSlug);
      }
      showToast("Welcome to the organization!", "success");
      setStep("docs");
    } catch (err) {
      setError(err.message || "Failed to accept invitation");
    } finally {
      setLoading(false);
    }
  }

  async function handleCreateOrg() {
    if (!createForm.name.trim()) return;
    setError("");
    setLoading(true);
    try {
      const slug = createForm.slug.trim() || createForm.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
      const result = await organizationsAPI.createOrganization({ name: createForm.name.trim(), slug, description: createForm.description.trim() || undefined });
      if (result?.slug) {
        await switchOrganization(result.slug);
      }
      showToast("Organization created!", "success");
      setStep("docs");
    } catch (err) {
      setError(err.message || "Failed to create organization");
    } finally {
      setLoading(false);
    }
  }

  async function handleUploadDocs() {
    if (orgDocs.length === 0) {
      return;
    }
    setUploading(true);
    try {
      await Promise.all(
        orgDocs.map((file) => organizationsAPI.uploadDocument(orgId, file, "Policy"))
      );
      showToast(`${orgDocs.length} document(s) uploaded`, "success");
      setOrgDocs([]);
      const data = await organizationsAPI.listDocuments(orgId);
      setUploadedDocs(data?.documents || data || []);
    } catch {
      showToast("Some uploads may have failed — you can upload more later from Settings", "warning");
    } finally {
      setUploading(false);
    }
  }

  async function handleProcessDocuments() {
    if (!orgId || unprocessedCount === 0) return;
    setProcessing(true);
    try {
      const result = await organizationsAPI.processDocuments(orgId);
      if (result?.status === "noop") {
        showToast(result.message || "No new documents to process", "warning");
        setProcessing(false);
      } else {
        showToast("Processing started — this runs in the background", "info");
        setProcessingTaskId(result.task_id);
        startPolling(result.task_id);
        // Do not reset processing=false here; polling handles completion
      }
    } catch (err) {
      showToast(err.message || "Failed to process documents", "error");
      setProcessing(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg px-4">
      <LimboHeader />
      <div className="w-full max-w-lg pt-12">
        <div className="mb-8 flex items-center justify-center gap-2">
          <img src={logoUrl} alt="" className="h-8 w-8" />
          <span className="font-display text-xl font-bold text-text">CognitivTrust</span>
        </div>

        <div className="rounded-md border border-border bg-surface p-8">
          {/* ── Step: Choose ── */}
          {step === "choose" && (
            <>
              <h2 className="font-display text-xl font-bold text-text text-center">Get started</h2>
              <p className="mt-2 text-center text-sm text-text-2">
                Join an existing organization to start using the platform.
              </p>
              <div className="mt-8 space-y-4">
                <button
                  onClick={() => setStep("join")}
                  className="group flex w-full items-center gap-4 rounded-md border border-border bg-surface-2 p-5 text-left transition-colors hover:border-accent/50"
                >
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-md bg-accent/10 text-accent">
                    <UserPlus size={24} />
                  </div>
                  <div className="flex-1">
                    <div className="font-medium text-text">Join an organization</div>
                    <div className="mt-0.5 text-sm text-text-2">Use an invitation link or token from your team admin</div>
                  </div>
                  <ArrowRight size={18} className="text-text-3 group-hover:text-accent" />
                </button>
                <button
                  onClick={() => setStep("create")}
                  className="group flex w-full items-center gap-4 rounded-md border border-border bg-surface-2 p-5 text-left transition-colors hover:border-accent/50"
                >
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-md bg-accent/10 text-accent">
                    <Building2 size={24} />
                  </div>
                  <div className="flex-1">
                    <div className="font-medium text-text">Create an organization</div>
                    <div className="mt-0.5 text-sm text-text-2">Set up a new organization and invite your team</div>
                  </div>
                  <ArrowRight size={18} className="text-text-3 group-hover:text-accent" />
                </button>
              </div>
            </>
          )}

          {/* ── Step: Join ── */}
          {step === "join" && (
            <>
              <button
                onClick={() => { setStep("choose"); setInvitation(null); setError(""); setToken(""); }}
                className="mb-4 inline-flex items-center gap-1 text-sm text-text-2 hover:text-text"
              >
                <ArrowLeft size={14} /> Back
              </button>
              <h2 className="font-display text-xl font-bold text-text">Join an organization</h2>
              <p className="mt-2 text-sm text-text-2">
                Paste the invitation link or token you received from your team administrator.
              </p>

              {error && (
                <div className="mt-4 rounded-sm border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">{error}</div>
              )}

              <div className="mt-6">
                <label className="mb-1.5 block text-sm font-medium text-text">Invitation link or token</label>
                <input
                  type="text"
                  value={token}
                  onChange={(e) => { setToken(e.target.value); setInvitation(null); setError(""); }}
                  placeholder="https://…/invitations/TOKEN/accept  or  paste token"
                  className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent"
                />
              </div>

              {invitation && (
                <div className="mt-4 flex items-center gap-3 rounded-sm border border-emerald/30 bg-emerald/10 p-4">
                  <CheckCircle size={20} className="text-emerald shrink-0" />
                  <div>
                    <div className="text-sm font-medium text-text">
                      {invitation.organization?.display_name || invitation.organization?.name || "Organization"}
                    </div>
                    <div className="text-xs text-text-2">
                      Invited as <span className="capitalize">{invitation.role || "member"}</span>
                    </div>
                  </div>
                </div>
              )}

              <div className="mt-6 flex gap-3">
                {!invitation ? (
                  <button
                    onClick={handlePreview}
                    disabled={!token.trim() || loading}
                    className="flex-1 rounded-sm bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50"
                  >
                    {loading ? "Checking…" : "Verify token"}
                  </button>
                ) : (
                  <button
                    onClick={handleAccept}
                    disabled={loading}
                    className="flex-1 rounded-sm bg-emerald py-2.5 text-sm font-medium text-white transition-colors hover:bg-emerald/90 disabled:opacity-50"
                  >
                    {loading ? "Joining…" : "Accept & join"}
                  </button>
                )}
              </div>
            </>
          )}

          {/* ── Step: Create ── */}
          {step === "create" && (
            <>
              <button
                onClick={() => { setStep("choose"); setError(""); }}
                className="mb-4 inline-flex items-center gap-1 text-sm text-text-2 hover:text-text"
              >
                <ArrowLeft size={14} /> Back
              </button>
              <h2 className="font-display text-xl font-bold text-text">Create an organization</h2>
              <p className="mt-2 text-sm text-text-2">Set up a new organization on the Free plan. You can upgrade later.</p>

              {error && (
                <div className="mt-4 rounded-sm border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">{error}</div>
              )}

              <div className="mt-6 space-y-4">
                <div>
                  <label className="mb-1.5 block text-sm font-medium text-text">Organization name</label>
                  <input
                    type="text"
                    value={createForm.name}
                    onChange={(e) => {
                      const name = e.target.value;
                      const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
                      setCreateForm({ ...createForm, name, slug });
                    }}
                    placeholder="My Company"
                    className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-sm font-medium text-text">Slug</label>
                  <input
                    type="text"
                    value={createForm.slug}
                    onChange={(e) => setCreateForm({ ...createForm, slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "") })}
                    placeholder="my-company"
                    className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-sm font-medium text-text">Description <span className="text-text-3">(optional)</span></label>
                  <input
                    type="text"
                    value={createForm.description}
                    onChange={(e) => setCreateForm({ ...createForm, description: e.target.value })}
                    placeholder="Brief description of your organization"
                    className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent"
                  />
                </div>
              </div>

              <div className="mt-6">
                <button
                  onClick={handleCreateOrg}
                  disabled={!createForm.name.trim() || loading}
                  className="w-full rounded-sm bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50"
                >
                  {loading ? "Creating…" : "Create organization"}
                </button>
              </div>
            </>
          )}

          {/* ── Step: Document Upload ── */}
          {step === "docs" && (
            <>
              <div className="mb-2 flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-md bg-accent/10 text-accent">
                  <Upload size={20} />
                </div>
                <div>
                  <h2 className="font-display text-lg font-bold text-text">Upload Organization Documents</h2>
                  <p className="text-xs text-text-2">Optional — helps the AI engine understand your policies</p>
                </div>
              </div>

              <p className="mt-4 text-sm text-text-2 leading-relaxed">
                Upload your organization's coding standards, security policies, compliance requirements, and any other governance documents.
                The AI engine uses these to provide context-aware security analysis.
              </p>

              {processingTaskId && (
                <div className="mt-4 flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-600 dark:text-amber-400">
                  <Loader2 size={14} className="animate-spin shrink-0" />
                  <span>Processing documents in the background… You can continue or navigate away.</span>
                </div>
              )}

              <div className="mt-6">
                <FileUpload
                  accept=".md,.txt,.pdf,.doc,.docx,.json,.yaml,.yml"
                  multiple
                  maxSizeMB={25}
                  label="Organization documents"
                  hint="Drag and drop files here — coding standards, security policies, compliance docs"
                  onFilesSelected={setOrgDocs}
                />
              </div>

              {uploadedDocs.length > 0 && (
                <div className="mt-6 rounded-sm border border-border bg-surface-2 p-4">
                  <div className="mb-2 text-sm font-medium text-text">Uploaded documents</div>
                  <div className="space-y-2">
                    {uploadedDocs.map((doc) => (
                      <div key={doc.id} className="flex items-center justify-between text-xs text-text-2">
                        <span className="truncate pr-3">{doc.filename}</span>
                        <span>{doc.is_processed ? "Processed" : "Ready to process"}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="mt-6 flex gap-3">
                <button
                  onClick={() => nav("/dashboard", { replace: true })}
                  className="flex-1 rounded-sm border border-border py-2.5 text-sm font-medium text-text-2 transition-colors hover:bg-surface-2"
                >
                  Skip for now
                </button>
                <button
                  onClick={handleUploadDocs}
                  disabled={uploading || orgDocs.length === 0}
                  className="flex-1 rounded-sm bg-accent py-2.5 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50"
                >
                  {uploading ? "Uploading…" : `Upload ${orgDocs.length} file(s)`}
                </button>
                <button
                  onClick={handleProcessDocuments}
                  disabled={processing || uploadedDocs.length === 0 || unprocessedCount === 0}
                  className="flex-1 rounded-sm bg-emerald py-2.5 text-sm font-medium text-white transition-colors hover:bg-emerald/90 disabled:opacity-50"
                >
                  {processing ? "Processing…" : "Process Documents"}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
