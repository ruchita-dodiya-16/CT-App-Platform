import React, { useRef, useState, useCallback, useEffect } from "react";
import { Upload, X, FileText, Folder } from "lucide-react";

/**
 * Recursively walk a FileSystemEntry and collect all File objects (flat).
 * readEntries() may return results in batches, so we loop until exhausted.
 */
async function collectFilesFromEntry(entry) {
  if (entry.isFile) {
    return new Promise((resolve) => entry.file(resolve, () => resolve(null)));
  }
  if (entry.isDirectory) {
    const reader = entry.createReader();
    const allEntries = [];
    await new Promise((resolve) => {
      function readBatch() {
        reader.readEntries((batch) => {
          if (!batch.length) return resolve();
          allEntries.push(...batch);
          readBatch();
        }, resolve);
      }
      readBatch();
    });
    const nested = await Promise.all(allEntries.map(collectFilesFromEntry));
    return nested.flat().filter(Boolean);
  }
  return [];
}

/**
 * Filter a file list by the accept string (e.g. ".md,.txt,.pdf").
 * When a folder is selected the browser ignores the accept attribute,
 * so we enforce it manually here.
 */
function filterByAccept(files, accept) {
  if (!accept || accept === "*") return files;
  const exts = accept.split(",").map((s) => s.trim().toLowerCase());
  return files.filter((f) => exts.some((ext) => f.name.toLowerCase().endsWith(ext)));
}

export default function FileUpload({
  accept = "*",
  multiple = true,
  maxSizeMB = 25,
  onFilesSelected,
  label = "Upload files",
  hint = "Drag and drop files or folders here, or browse below",
  /** Increment from parent to clear the file list. */
  resetKey = 0,
  /**
   * Set to false when the parent renders its own file list (e.g. with
   * per-file upload status). Defaults to true for backward-compat.
   */
  showFileList = true,
}) {
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const [files, setFiles] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState("");
  const [skipped, setSkipped] = useState(0);

  // Wire up webkitdirectory on the folder input (React doesn't forward it natively)
  useEffect(() => {
    if (folderInputRef.current) {
      folderInputRef.current.setAttribute("webkitdirectory", "");
      folderInputRef.current.setAttribute("mozdirectory", "");
    }
  }, []);

  // Clear internal state when parent signals a reset
  useEffect(() => {
    if (resetKey === 0) return;
    setFiles([]);
    setError("");
    setSkipped(0);
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (folderInputRef.current) folderInputRef.current.value = "";
  }, [resetKey]);

  const processFiles = useCallback(
    (incoming, fromFolder = false) => {
      setError("");
      setSkipped(0);

      // When coming from a folder picker/drop, filter by accepted extensions
      // (webkitdirectory ignores the accept attribute)
      const accepted = fromFolder ? filterByAccept(incoming, accept) : incoming;
      const filteredOut = incoming.length - accepted.length;
      if (filteredOut > 0) setSkipped(filteredOut);

      const valid = [];
      for (const f of accepted) {
        if (f.size > maxSizeMB * 1024 * 1024) {
          setError(`"${f.name}" exceeds ${maxSizeMB} MB limit`);
          continue;
        }
        valid.push(f);
      }

      const next = multiple ? [...files, ...valid] : valid.slice(0, 1);
      setFiles(next);
      onFilesSelected?.(next);
    },
    [files, maxSizeMB, multiple, onFilesSelected, accept]
  );

  // Drop handler — supports both files and folders via DataTransferItem API
  const handleDrop = useCallback(
    async (e) => {
      e.preventDefault();
      setDragOver(false);
      const items = [...(e.dataTransfer?.items ?? [])];
      if (!items.length) return;

      // Check whether any item is a directory
      let hasDirectory = false;
      const collected = await Promise.all(
        items.map((item) => {
          const entry = item.webkitGetAsEntry?.();
          if (entry) {
            if (entry.isDirectory) hasDirectory = true;
            return collectFilesFromEntry(entry);
          }
          const file = item.getAsFile?.();
          return file ? [file] : [];
        })
      );

      processFiles(collected.flat().filter(Boolean), hasDirectory);
    },
    [processFiles]
  );

  const handleFileChange = useCallback(
    (e) => {
      if (e.target.files?.length) processFiles([...e.target.files], false);
      e.target.value = "";
    },
    [processFiles]
  );

  const handleFolderChange = useCallback(
    (e) => {
      if (e.target.files?.length) processFiles([...e.target.files], true);
      e.target.value = "";
    },
    [processFiles]
  );

  function removeFile(index) {
    const next = files.filter((_, i) => i !== index);
    setFiles(next);
    onFilesSelected?.(next);
  }

  return (
    <div>
      <label className="mb-1.5 block text-sm font-medium text-text">{label}</label>

      <div
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        className={`rounded-md border-2 border-dashed p-8 text-center transition-colors ${
          dragOver
            ? "border-accent bg-accent/5"
            : "border-border hover:border-border-hover"
        }`}
      >
        <Upload className="mx-auto h-8 w-8 text-text-3 mb-3" />
        <p className="text-sm text-text-2">{hint}</p>
        <p className="mt-1 text-xs text-text-3">
          Max {maxSizeMB} MB per file{accept !== "*" ? ` · ${accept}` : ""}
        </p>

        <div className="mt-4 flex items-center justify-center gap-2">
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-text-2 transition-colors hover:border-border-hover hover:text-text"
          >
            Browse Files
          </button>
          <button
            type="button"
            onClick={() => folderInputRef.current?.click()}
            className="flex items-center gap-1.5 rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-text-2 transition-colors hover:border-border-hover hover:text-text"
          >
            <Folder size={12} />
            Browse Folder
          </button>
        </div>

        {/* File picker */}
        <input
          ref={fileInputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          onChange={handleFileChange}
          className="hidden"
        />
        {/* Folder picker — webkitdirectory set via useEffect */}
        <input
          ref={folderInputRef}
          type="file"
          multiple
          onChange={handleFolderChange}
          className="hidden"
        />
      </div>

      {error && <p className="mt-2 text-xs text-rose">{error}</p>}
      {skipped > 0 && (
        <p className="mt-1 text-xs text-text-3">
          {skipped} file{skipped > 1 ? "s" : ""} skipped (unsupported type)
        </p>
      )}

      {showFileList && files.length > 0 && (
        <ul className="mt-3 space-y-2">
          {files.map((f, i) => (
            <li
              key={`${f.name}-${i}`}
              className="flex items-center gap-3 rounded-sm border border-border bg-surface-2 px-3 py-2 text-sm"
            >
              <FileText className="h-4 w-4 text-text-3 shrink-0" />
              <span className="flex-1 truncate text-text">{f.name}</span>
              <span className="text-xs text-text-3">{(f.size / 1024).toFixed(0)} KB</span>
              <button
                onClick={(e) => { e.stopPropagation(); removeFile(i); }}
                className="text-text-3 hover:text-rose"
              >
                <X className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
