import React, { useEffect, useRef, useState, useCallback } from "react";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { organizationsAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Badge, DataTable, ConfirmDialog, FileUpload, Select } from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import { FileText, Loader2, Upload, Trash2, CheckCircle2, XCircle, RotateCcw, Clock, X } from "lucide-react";
import { usePermissionContext } from "../../contexts/PermissionContext.jsx";
import { classifyFiles } from "../../utils/fileHash.js";

const DOC_CATEGORIES = ["SOP", "Policy", "Compliance", "Standards", "Other"];
const POLL_INTERVAL_MS = 3000;
const STORAGE_KEY = "ct_doc_processing_task";

/** Persist / clear task-id across navigations and refreshes. */
function saveTaskId(orgId, taskId) {
  if (taskId) {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ orgId, taskId }));
  } else {
    sessionStorage.removeItem(STORAGE_KEY);
  }
}

function loadTaskId(orgId) {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed.orgId === orgId ? parsed.taskId : null;
  } catch {
    return null;
  }
}

export default function SettingsDocumentsPage() {
  const { user } = useAuth();
  const { hasPermission } = usePermissionContext();
  const orgId = user?.orgId;
  const { data, loading, refetch } = useAPI(
    () => orgId ? organizationsAPI.listDocuments(orgId).catch(() => []) : Promise.resolve([]),
    [orgId]
  );
  // Staged files: each entry is { file: File, hash: string, isDuplicate: boolean }
  const [files, setFiles] = useState([]);
  const [uploadResetKey, setUploadResetKey] = useState(0);
  const [category, setCategory] = useState("Policy");

  // Upload progress state
  // queue item shape: { id, file, status: 'pending'|'uploading'|'done'|'failed', error }
  const [uploadQueue, setUploadQueue] = useState([]);
  const [uploadTotal, setUploadTotal] = useState(0);   // fixed when upload starts
  const [uploadDone, setUploadDone] = useState(0);     // count of successes so far
  const [uploading, setUploading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [processingTaskId, setProcessingTaskId] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const pollRef = useRef(null);

  const documents = data?.documents || data || [];
  const unprocessedCount = Array.isArray(documents)
    ? documents.filter((doc) => !doc.is_processed).length
    : 0;

  // Stop polling when the component unmounts
  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current); }, []);

  // On mount (or when orgId becomes available): resume polling if a task was
  // already running before the user navigated away or refreshed the page.
  useEffect(() => {
    if (!orgId) return;
    const savedTaskId = loadTaskId(orgId);
    if (savedTaskId && !processingTaskId) {
      setProcessing(true);
      setProcessingTaskId(savedTaskId);
      startPolling(savedTaskId);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId]);

  // Build a Set of SHA-256 hashes from already-uploaded documents.
  // Defined before the early return so hooks are always called in the same order.
  const knownHashes = new Set(
    (documents || []).map((d) => d.content_hash).filter(Boolean)
  );

  // Called by FileUpload when new files are picked/dropped.
  // Computes SHA-256 for each and marks duplicates immediately.
  const handleFilesSelected = useCallback(
    async (incoming) => {
      const classified = await classifyFiles(incoming, knownHashes);
      // Merge with existing staged files, skipping exact File-object duplicates
      setFiles((prev) => {
        const existingFileObjects = new Set(prev.map((s) => s.file));
        const next = [...prev];
        for (const item of classified) {
          if (!existingFileObjects.has(item.file)) next.push(item);
        }
        return next;
      });
    },
    // knownHashes reference changes each render; stringify for stable dep
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify([...knownHashes])]
  );

  if (!orgId) return <div className="py-16 text-center text-sm text-text-3">No organization selected.</div>;

  function stopPolling(taskId = null) {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = null;
    setProcessing(false);
    setProcessingTaskId(null);
    saveTaskId(orgId, null);
  }

  function startPolling(taskId) {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const status = await organizationsAPI.getProcessingStatus(orgId, taskId);
        if (status.state === "SUCCESS") {
          stopPolling();
          showToast(
            `Processing complete — ${status.processed_count ?? 0} document(s), ${status.rule_count ?? 0} rule(s) generated`,
            "success"
          );
          refetch();
        } else if (status.state === "FAILURE") {
          stopPolling();
          showToast(status.error || "Document processing failed", "error");
        }
        // PENDING / STARTED / PROGRESS — keep polling
      } catch {
        // Transient network error — keep polling
      }
    }, POLL_INTERVAL_MS);
  }


  async function handleUpload() {
    if (files.length === 0) return;

    // Build queue. Duplicates are skipped immediately (pre-marked as failed).
    const ts = Date.now();
    const queue = files.map(({ file, isDuplicate }, i) => ({
      id: `${file.name}-${i}-${ts}`,
      file,
      status: isDuplicate ? "failed" : "pending",
      error: isDuplicate ? "Duplicate: identical content already uploaded" : null,
    }));

    const uploadable = queue.filter((q) => q.status === "pending");
    setUploadQueue(queue);
    setUploadTotal(uploadable.length);
    setUploadDone(0);
    setFiles([]);
    setUploadResetKey((k) => k + 1);
    setUploading(true);

    let successCount = 0;

    await Promise.allSettled(
      uploadable.map(async ({ id, file }) => {
        setUploadQueue((q) =>
          q.map((item) => (item.id === id ? { ...item, status: "uploading" } : item))
        );
        try {
          await organizationsAPI.uploadDocument(orgId, file, category);
          successCount++;
          setUploadDone((n) => n + 1);
          setUploadQueue((q) =>
            q.map((item) => (item.id === id ? { ...item, status: "done" } : item))
          );
          setTimeout(() => {
            setUploadQueue((q) => q.filter((item) => item.id !== id));
          }, 900);
        } catch (err) {
          const msg = err.message || "Upload failed";
          setUploadQueue((q) =>
            q.map((item) =>
              item.id === id ? { ...item, status: "failed", error: msg } : item
            )
          );
        }
      })
    );

    setUploading(false);

    if (successCount > 0) {
      showToast(`${successCount} document(s) uploaded`, "success");
      refetch();
    }
  }

  async function handleRetry(item) {
    setUploadQueue((q) =>
      q.map((i) => (i.id === item.id ? { ...i, status: "uploading", error: null } : i))
    );
    try {
      await organizationsAPI.uploadDocument(orgId, item.file, category);
      setUploadDone((n) => n + 1);
      setUploadTotal((n) => n + 1);
      setUploadQueue((q) =>
        q.map((i) => (i.id === item.id ? { ...i, status: "done" } : i))
      );
      setTimeout(() => {
        setUploadQueue((q) => q.filter((i) => i.id !== item.id));
      }, 900);
      refetch();
      showToast("File uploaded", "success");
    } catch (err) {
      setUploadQueue((q) =>
        q.map((i) =>
          i.id === item.id
            ? { ...i, status: "failed", error: err.message || "Upload failed" }
            : i
        )
      );
    }
  }

  function dismissFailed(id) {
    setUploadQueue((q) => q.filter((i) => i.id !== id));
  }

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await organizationsAPI.deleteDocument(orgId, deleteTarget.id);
      showToast("Document removed", "success");
      setDeleteTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to remove", "error");
    } finally {
      setDeleting(false);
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
        const taskId = result.task_id;
        setProcessingTaskId(taskId);
        saveTaskId(orgId, taskId);
        startPolling(taskId);
      }
    } catch (err) {
      showToast(err.message || "Failed to process documents", "error");
      setProcessing(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <FileText className="h-5 w-5 text-accent-2" />
        <h3 className="font-display text-base font-semibold text-text">Organization Documents</h3>
      </div>

      <p className="text-sm text-text-2">
        Upload SOPs, security policies, compliance requirements, and coding standards.
        These documents help the AI engine provide context-aware governance and analysis.
      </p>

      {processingTaskId && (
        <div className="flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-600 dark:text-amber-400">
          <Loader2 size={14} className="animate-spin shrink-0" />
          <span>Processing documents in the background… You can navigate away — we'll notify you when done.</span>
        </div>
      )}

      {hasPermission("documents:write") && (
      <div className="rounded-md border border-border bg-surface p-6 space-y-3">
        <div className="flex items-center gap-3">
          <label className="text-xs font-medium uppercase tracking-wider text-text-3">Category</label>
          <div className="w-40">
            <Select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Document category">
              {DOC_CATEGORIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </Select>
          </div>
        </div>
        <FileUpload
          accept=".md,.txt,.pdf,.doc,.docx,.json,.yaml,.yml"
          multiple
          maxSizeMB={25}
          label="Upload documents"
          hint="Drag and drop files or folders — SOPs, policies, standards, compliance docs"
          onFilesSelected={handleFilesSelected}
          resetKey={uploadResetKey}
          showFileList={false}
        />

        {/* Staged file list + upload button */}
        {files.length > 0 && (
          <div className="space-y-2">
            <ul className="space-y-1">
              {files.map(({ file: f, isDuplicate }, i) => (
                <li
                  key={`${f.name}-${i}`}
                  className={`flex items-center gap-3 rounded-sm border px-3 py-2 text-sm ${
                    isDuplicate
                      ? "border-amber-500/30 bg-amber-500/5"
                      : "border-border bg-surface-2"
                  }`}
                >
                  <FileText className={`h-4 w-4 shrink-0 ${isDuplicate ? "text-amber-500" : "text-text-3"}`} />
                  <span className="flex-1 truncate text-text">{f.name}</span>
                  {isDuplicate && (
                    <span className="shrink-0 rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-500">
                      Duplicate
                    </span>
                  )}
                  <span className="shrink-0 text-xs text-text-3">{(f.size / 1024).toFixed(0)} KB</span>
                  <button
                    type="button"
                    onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))}
                    className="text-text-3 hover:text-rose"
                  >
                    <X size={14} />
                  </button>
                </li>
              ))}
            </ul>
            {files.some((s) => !s.isDuplicate) ? (
              <div className="flex items-center justify-between">
                {files.some((s) => s.isDuplicate) && (
                  <p className="text-xs text-amber-500">
                    {files.filter((s) => s.isDuplicate).length} duplicate{files.filter((s) => s.isDuplicate).length > 1 ? "s" : ""} will be skipped
                  </p>
                )}
                <Button onClick={handleUpload} loading={uploading} size="sm" className="ml-auto">
                  <Upload size={14} /> Upload {files.filter((s) => !s.isDuplicate).length} file{files.filter((s) => !s.isDuplicate).length > 1 ? "s" : ""}
                </Button>
              </div>
            ) : (
              <p className="text-xs text-amber-500">All staged files are duplicates — nothing to upload.</p>
            )}
          </div>
        )}

        {/* Upload progress + per-file status */}
        {uploadQueue.length > 0 && (
          <div className="space-y-3 rounded-md border border-border bg-surface-2 p-4">
            {/* Progress bar */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs text-text-3">
                <span>
                  {uploading
                    ? `Uploading… ${uploadDone} of ${uploadTotal}`
                    : `${uploadDone} of ${uploadTotal} uploaded`}
                </span>
                <span>{Math.round((uploadDone / (uploadTotal || 1)) * 100)}%</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface">
                <div
                  className="h-full rounded-full bg-accent transition-all duration-500"
                  style={{ width: `${(uploadDone / (uploadTotal || 1)) * 100}%` }}
                />
              </div>
            </div>

            {/* Per-file rows */}
            <ul className="space-y-1.5">
              {uploadQueue.map((item) => (
                <li
                  key={item.id}
                  className={`flex items-start gap-3 rounded-sm px-3 py-2 text-sm transition-opacity ${
                    item.status === "done" ? "opacity-40" : ""
                  }`}
                >
                  {/* Status icon */}
                  <span className="mt-px shrink-0">
                    {item.status === "pending" && (
                      <Clock size={14} className="text-text-3" />
                    )}
                    {item.status === "uploading" && (
                      <Loader2 size={14} className="animate-spin text-accent-2" />
                    )}
                    {item.status === "done" && (
                      <CheckCircle2 size={14} className="text-emerald" />
                    )}
                    {item.status === "failed" && (
                      <XCircle size={14} className="text-rose" />
                    )}
                  </span>

                  <div className="min-w-0 flex-1">
                    <span className="block truncate text-text">{item.file.name}</span>
                    {item.status === "failed" && item.error && (
                      <span className="block text-xs text-rose mt-0.5">{item.error}</span>
                    )}
                  </div>

                  <span className="shrink-0 text-xs text-text-3">
                    {(item.file.size / 1024).toFixed(0)} KB
                  </span>

                  {item.status === "failed" && (
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        title="Retry"
                        onClick={() => handleRetry(item)}
                        className="rounded p-1 text-text-3 hover:text-accent-2"
                      >
                        <RotateCcw size={13} />
                      </button>
                      <button
                        type="button"
                        title="Dismiss"
                        onClick={() => dismissFailed(item.id)}
                        className="rounded p-1 text-text-3 hover:text-rose"
                      >
                        <X size={13} />
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      )}

      <div className="rounded-md border border-border bg-surface">
        <div className="border-b border-border px-5 py-4 flex items-center gap-2">
          <FileText size={16} className="text-text-3" />
          <h3 className="text-sm font-semibold text-text">Uploaded Documents</h3>
          {documents.length > 0 && (
            <div className="ml-auto">
              <Button
                onClick={handleProcessDocuments}
                loading={processing}
                disabled={processing || unprocessedCount === 0}
                size="sm"
              >
                Process Documents
              </Button>
            </div>
          )}
        </div>
        {loading ? (
          <div className="space-y-2 px-5 py-8">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
            <Skeleton className="h-4 w-4/6" />
          </div>
        ) : !Array.isArray(documents) || documents.length === 0 ? (
          <div className="py-8 text-center text-sm text-text-3">
            No documents uploaded yet. Upload your organization's policies and standards above.
          </div>
        ) : (
          <DataTable
            columns={[
              { key: "filename", label: "File", render: (r) => <span className="font-mono text-xs">{r.filename || r.name}</span> },
              { key: "category", label: "Category", render: (r) => r.category ? <Badge variant="default">{r.category}</Badge> : "—" },
              {
                key: "status",
                label: "Status",
                render: (r) => {
                  if (r.is_processed) return <Badge variant="success">Processed</Badge>;
                  if (processing) {
                    return (
                      <Badge variant="warning" className="flex items-center gap-1">
                        <Loader2 size={11} className="animate-spin" /> Processing…
                      </Badge>
                    );
                  }
                  return <Badge variant="warning">Ready to process</Badge>;
                },
              },
              { key: "created_at", label: "Uploaded", render: (r) => (r.created_at || r.uploaded_at) ? new Date(r.created_at || r.uploaded_at).toLocaleDateString() : "—" },
              {
                key: "uploaded_by",
                label: "By",
                render: (r) => {
                  const label = r.uploaded_by_email || r.uploaded_by_name || (r.uploaded_by != null ? String(r.uploaded_by) : "") || "—";
                  const full = [r.uploaded_by_name, r.uploaded_by_email].filter(Boolean).join(" · ") || label;
                  return (
                    <span title={full} className="block max-w-[200px] truncate text-xs text-text-2">
                      {label}
                    </span>
                  );
                },
              },
              ...(hasPermission("documents:delete") ? [{
                key: "actions",
                label: "",
                render: (r) => (
                  <button onClick={() => setDeleteTarget(r)} className="rounded-sm p-1.5 text-text-3 hover:text-rose">
                    <Trash2 size={14} />
                  </button>
                ),
              }] : []),
            ]}
            data={documents}
          />
        )}
      </div>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Remove document?"
        message={`"${deleteTarget?.filename || deleteTarget?.name}" will be permanently removed.`}
        confirmLabel="Remove"
        danger
        loading={deleting}
      />
    </div>
  );
}
