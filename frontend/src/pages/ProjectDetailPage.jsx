import React, { useState, useEffect, useRef, useCallback } from "react";
import mermaid from "mermaid";
import { useParams, useNavigate } from "react-router-dom";
import { useAPI } from "../hooks/useAPI.js";
import { useEnvironments } from "../hooks/useEnvironments.js";
import { projectAnalysisAPI, pluginAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import {
  Button,
  Badge,
  ConfirmDialog,
  FileUpload,
  Tabs,
  EmptyState,
  DataTable,
  Modal,
  Select,
  RepoGroupedList,
  PROVIDER_LABELS,
  groupReposByProviderOrg,
} from "../components/ui/index.js";
import { BoneYardSkeleton, Skeleton } from "../components/Skeleton.jsx";
import {
  ArrowLeft,
  Building2,
  Rocket,
  Trash2,
  FolderOpen,
  GitBranch,
  FileText,
  BarChart3,
  Link as LinkIcon,
  Plus,
  Pencil,
  Check,
  X,
  Archive,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Search,
  MapPin,
  Wrench,
  BookOpen,
  Zap,
  Network,
  Copy,
  Check as CheckIcon,
  Maximize2,
  Minimize2,
  ScanSearch,
  Loader2,
  Upload,
  CheckCircle2,
  XCircle,
  RotateCcw,
  Clock,
  WifiOff,
  ExternalLink,
  Tag,
} from "lucide-react";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import { classifyFiles } from "../utils/fileHash.js";
import { RunsTab } from "../components/project/RunsTab/index.jsx";
import ReadinessTab from "../components/readiness/ReadinessTab.jsx";
import { VITE_PRS_PROJECT_TAB_ENABLED } from "../runtime-env.js";

/**
 * Neutral env tag — matches the project listing page display.
 * Used in both the page header and the Overview details card.
 */
function EnvNeutralTag({ env }) {
  if (!env) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded border border-border bg-surface-2 px-1.5 py-0.5 text-[11px] text-text-3 font-medium">
      <Tag size={10} className="shrink-0" />
      {env.label}
    </span>
  );
}

/**
 * Colored badge — used only inside the picker dropdown options so the user
 * can visually distinguish environments when selecting.
 */
function EnvColorBadge({ env }) {
  if (!env) return null;
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${env.cls}`}>
      {env.label}
    </span>
  );
}

/**
 * Shared environment picker dropdown used in the Overview details card and
 * in the Onboarding step.  Renders a list of env options + "Add custom" input.
 */
function EnvPickerDropdown({ envs, currentValue, saving, onSelect, onClear, onAdd, onRemove }) {
  const [adding, setAdding] = useState(false);
  const [newLabel, setNewLabel] = useState("");
  const inputRef = useRef(null);

  useEffect(() => {
    if (adding) inputRef.current?.focus();
  }, [adding]);

  async function handleAdd() {
    if (!newLabel.trim()) { setAdding(false); return; }
    await onAdd(newLabel);
    setNewLabel("");
    setAdding(false);
  }

  return (
    <div className="p-1.5 space-y-0.5">
      {envs.map((opt) => (
        <div key={opt.value} className="flex items-center gap-1">
          <button
            onClick={() => onSelect(opt.value)}
            disabled={saving}
            className={`flex flex-1 items-center gap-2 rounded-sm px-2.5 py-1.5 text-xs transition-colors hover:bg-surface-2 ${
              currentValue === opt.value ? "font-semibold text-text" : "text-text-2"
            }`}
          >
            <span className={`h-2 w-2 shrink-0 rounded-full ${opt.dot}`} />
            {opt.label}
            {currentValue === opt.value && <Check size={10} className="ml-auto text-accent-2" />}
          </button>
          {!opt.isDefault && onRemove && (
            <button
              onClick={() => onRemove(opt.value)}
              disabled={saving}
              className="rounded-sm p-1 text-text-3 hover:text-rose transition-colors"
              title={`Remove "${opt.label}"`}
            >
              <X size={10} />
            </button>
          )}
        </div>
      ))}
      {currentValue && (
        <button
          onClick={onClear}
          disabled={saving}
          className="flex w-full items-center gap-2 rounded-sm px-2.5 py-1.5 text-xs text-text-3 hover:bg-surface-2 hover:text-rose border-t border-border mt-1 pt-2"
        >
          <X size={10} /> Clear
        </button>
      )}
      {/* Add custom environment */}
      <div className="border-t border-border mt-1 pt-1.5">
        {adding ? (
          <div className="flex items-center gap-1 px-1">
            <input
              ref={inputRef}
              value={newLabel}
              onChange={(e) => setNewLabel(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAdd();
                if (e.key === "Escape") { setAdding(false); setNewLabel(""); }
              }}
              placeholder="e.g. QA, Preview…"
              className="flex-1 rounded border border-border bg-bg px-2 py-1 text-xs text-text placeholder:text-text-3 outline-none focus:border-accent"
            />
            <button onClick={handleAdd} disabled={saving || !newLabel.trim()} className="rounded p-1 text-accent-2 hover:bg-accent/10">
              <Check size={12} />
            </button>
            <button onClick={() => { setAdding(false); setNewLabel(""); }} className="rounded p-1 text-text-3 hover:bg-surface-2">
              <X size={12} />
            </button>
          </div>
        ) : (
          <button
            onClick={() => setAdding(true)}
            className="flex w-full items-center gap-1.5 rounded-sm px-2.5 py-1.5 text-xs text-text-3 hover:bg-surface-2 hover:text-text"
          >
            <Plus size={10} /> Add custom…
          </button>
        )}
      </div>
    </div>
  );
}

const PROJECT_TABS = [
  { id: "overview", label: "Overview" },
  { id: "readiness", label: "Readiness" },
  { id: "repos", label: "Repositories" },
  { id: "architecture", label: "Architecture" },
  { id: "results", label: "Analysis Results" },
  { id: "pr-analytics", label: "PR Analytics" },
  { id: "runs", label: "Runs" },
  { id: "documents", label: "Documents" },
];

const DOC_TYPES = ["PRD", "Design/Figma", "Requirements", "Architecture", "Config", "Other"];

// ── Mermaid source transformation layer ─────────────────────────────────────
// Applied before rendering to fix common Claude SDK output quirks.
// Mirrors the backend validate_mermaid_diagram rules so fixes match exactly
// what the backend expects. Returns a normalised string; original is preserved.
const MERMAID_DIRECTIVE_RE = /^(flowchart|graph|sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|gantt|pie|gitGraph|mindmap)\b/i;

// Tokens the backend validator explicitly bans.
const BANNED_TOKENS = ["[GET", "[POST", "[(", ")]", "]]", "<--", "==>", ":::"];

/**
 * Clean and wrap a node label for display.
 * Strips any raw HTML tags the AI may emit, replaces special chars with
 * readable equivalents, then word-wraps with newline characters.
 * NO HTML is injected — labels stay plain-text safe.
 */
function wrapMermaidLabel(text, maxLineLen = 40) {
  let clean = text
    .replace(/<br\s*\/?>/gi, " ")       // flatten AI-injected <br> to space
    .replace(/<[^>]+>/g, "")            // strip any other HTML tags
    .replace(/&amp;/gi, "&")            // unescape double-encoded entities
    .replace(/&lt;/gi,  "<")
    .replace(/&gt;/gi,  ">")
    .replace(/&quot;/gi, "'")
    .replace(/\s+/g, " ")
    .trim();

  if (clean.length <= maxLineLen) return clean;
  return clean; // keep single-line; Mermaid handles wrapping via config
}

// ── Category palette ─────────────────────────────────────────────────────────

// clusterBg/clusterBorder: dark navy zones — match the dark canvas feel.
// nodeFill stays pastel so nodes pop out clearly from the dark container.
const CAT_BLUE   = ["#dbeafe", "#2563eb", "#1e3a5f", "#161b22", "#2a5a9e"];
const CAT_GREEN  = ["#dcfce7", "#16a34a", "#14532d", "#161b22", "#256d39"];
const CAT_PURPLE = ["#f3e8ff", "#9333ea", "#3b0764", "#161b22", "#6e45c8"];
const CAT_AMBER  = ["#fef9c3", "#b45309", "#78350f", "#161b22", "#9a7820"];
const CAT_TEAL   = ["#ccfbf1", "#0d9488", "#134e4a", "#161b22", "#2a8a85"];
const CAT_ROSE   = ["#ffe4e6", "#e11d48", "#881337", "#161b22", "#9a3a70"];
const CAT_ORANGE = ["#ffedd5", "#c2410c", "#431407", "#161b22", "#9a5520"];
const DEFAULT_CAT = CAT_BLUE;

const CATEGORY_KEYWORDS = [
  { keys: ["frontend", "client", "ui", "web", "mobile", "browser", "app", "react", "next"], pal: CAT_BLUE },
  { keys: ["backend", "api", "server", "service", "gateway", "controller", "route", "endpoint", "handler", "fastapi", "express", "rest"], pal: CAT_GREEN },
  { keys: ["database", "db", "storage", "cache", "redis", "postgres", "mongo", "mysql", "dynamo", "s3", "data layer", "data store", "persistence"], pal: CAT_PURPLE },
  { keys: ["auth", "security", "identity", "oauth", "jwt", "login", "session", "rbac", "permission", "credential", "secret"], pal: CAT_AMBER },
  { keys: ["external", "third", "integrat", "webhook", "payment", "stripe", "twilio", "sendgrid", "vendor"], pal: CAT_TEAL },
  { keys: ["infra", "deploy", "ci", "cd", "docker", "k8s", "kubernetes", "cloud", "aws", "gcp", "azure", "terraform", "helm"], pal: CAT_ROSE },
  { keys: ["queue", "message", "event", "kafka", "rabbit", "worker", "job", "pubsub", "sqs", "celery", "cron"], pal: CAT_ORANGE },
];

const FALLBACK_PALETTES = [CAT_BLUE, CAT_GREEN, CAT_PURPLE, CAT_AMBER, CAT_TEAL, CAT_ROSE, CAT_ORANGE];

function categorizeName(name) {
  const lower = (name || "").toLowerCase();
  for (const cat of CATEGORY_KEYWORDS) {
    if (cat.keys.some((k) => lower.includes(k))) return cat.pal;
  }
  return null;
}

// ── Map any hex colour to the nearest palette entry by HSL hue ───────────────
// Used to translate AI-generated classDef fill colours into our pastel palette,
// so semantic node types (securityRisk=red, sensitiveData=yellow, etc.) keep
// their intended meaning but with our contrast-safe colour system.
function colorToPalette(hex) {
  const full = (hex.length === 4)
    ? "#" + hex[1]+hex[1] + hex[2]+hex[2] + hex[3]+hex[3]
    : hex;
  const r = parseInt(full.slice(1, 3), 16) / 255;
  const g = parseInt(full.slice(3, 5), 16) / 255;
  const b = parseInt(full.slice(5, 7), 16) / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  if (max === min) return DEFAULT_CAT; // achromatic
  let h = 0;
  if (max === r) h = ((g - b) / (max - min) + (g < b ? 6 : 0)) * 60;
  else if (max === g) h = ((b - r) / (max - min) + 2) * 60;
  else h = ((r - g) / (max - min) + 4) * 60;
  if (h < 20 || h >= 340) return CAT_ROSE;    // red / crimson
  if (h < 45)             return CAT_ORANGE;  // orange
  if (h < 70)             return CAT_AMBER;   // yellow / amber
  if (h < 155)            return CAT_GREEN;   // green / lime
  if (h < 195)            return CAT_TEAL;    // teal / cyan
  if (h < 265)            return CAT_BLUE;    // blue
  return                         CAT_PURPLE;  // violet / magenta
}

// ── Extract classDef class → palette mapping from Mermaid's <style> block ────
// Mermaid injects CSS like: .securityRisk > rect { fill: #ff6b6b; }
// We parse that fill and map it to our palette, then use it to colour nodes
// that carry that class — restoring the AI's semantic intent with our colours.
function parseClassDefPalettes(svg) {
  const styleEl = svg.querySelector("style");
  if (!styleEl) return {};
  const css = styleEl.textContent || "";
  const result = {};
  const re = /\.([A-Za-z][A-Za-z0-9_-]*)[^{]*\{[^}]*fill\s*:\s*(#[0-9a-fA-F]{3,6})/g;
  let m;
  while ((m = re.exec(css)) !== null) {
    const [, cls, fill] = m;
    if (!result[cls]) result[cls] = colorToPalette(fill.toLowerCase());
  }
  return result;
}

function applyShapeColors(container, fill, border) {
  container.querySelectorAll("rect, circle, ellipse, polygon, path.node").forEach((shape) => {
    if (shape.closest(".edgeLabel") || shape.closest("marker")) return;
    shape.style.fill        = fill;
    shape.style.stroke      = border;
    shape.style.strokeWidth = "2px";
  });
}

function applyTextColors(container, textColor) {
  const color = textColor || "#0f172a";
  // SVG <text> / <tspan> use fill; HTML foreignObject descendants use color
  container.querySelectorAll("text, tspan").forEach((el) => {
    el.style.fill       = color;
    el.style.fontWeight = "600";
  });
  container.querySelectorAll(".nodeLabel, foreignObject span, foreignObject div, foreignObject p").forEach((el) => {
    el.style.color      = color;
    el.style.fontWeight = "600";
  });
}

function polishSVG(svg) {
  if (!svg) return;

  const FONT = "ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif";

  // ── ① Map each node to a palette based on its parent cluster title ────────
  const nodeColorMap = new Map();
  let fallbackIdx = 0;

  svg.querySelectorAll(".cluster").forEach((cluster) => {
    const titleEl =
      cluster.querySelector(".cluster-label .nodeLabel") ||
      cluster.querySelector(".cluster-label text") ||
      cluster.querySelector("text");
    const title   = titleEl?.textContent || "";
    const palette = categorizeName(title) || FALLBACK_PALETTES[fallbackIdx++ % FALLBACK_PALETTES.length];
    // palette = [nodeFill, nodeBorder, nodeText, clusterBg, clusterBorder]
    const [,, , clusterBg, clusterBdr] = palette;

    // Subgraph container — use inline style to beat classDef CSS
    cluster.querySelectorAll(":scope > rect, :scope > polygon").forEach((r) => {
      r.style.fill        = clusterBg;
      r.style.stroke      = clusterBdr;
      r.style.strokeWidth = "1.5px";
      if (r.tagName === "rect") {
        r.setAttribute("rx", "10");
        r.setAttribute("ry", "10");
      }
    });

    // Subgraph title — light text on dark box background
    if (titleEl) {
      titleEl.style.fill          = "#c9d1d9";
      titleEl.style.color         = "#c9d1d9";
      titleEl.style.fontWeight    = "700";
      titleEl.style.fontSize      = "13px";
      titleEl.style.letterSpacing = "0.02em";
    }

    cluster.querySelectorAll(".node").forEach((node) => {
      if (!nodeColorMap.has(node)) nodeColorMap.set(node, palette);
    });
  });

  // ── ② Color every node ───────────────────────────────────────────────────
  // Priority: AI classDef semantic class → cluster title keyword → fallback default.
  // This restores the AI's intent (securityRisk=rose, sensitiveData=amber, etc.)
  // while keeping our contrast-safe pastel palette on every node.
  const classDefPalettes = parseClassDefPalettes(svg);

  svg.querySelectorAll(".node").forEach((node) => {
    // Check if Mermaid assigned a semantic classDef class to this node
    let palette = null;
    for (const cls of node.classList) {
      if (classDefPalettes[cls]) { palette = classDefPalettes[cls]; break; }
    }
    // Fall back to cluster-based or global default
    if (!palette) palette = nodeColorMap.get(node) || DEFAULT_CAT;

    const [nodeFill, nodeBorder, nodeText] = palette;
    applyShapeColors(node, nodeFill, nodeBorder);
    applyTextColors(node, nodeText);

    node.querySelectorAll("rect").forEach((r) => {
      r.setAttribute("rx", "8");
      r.setAttribute("ry", "8");
    });
  });

  // ── ③ Edges ───────────────────────────────────────────────────────────────
  const EDGE_COLOR = "#64748b";
  svg.querySelectorAll("path").forEach((p) => {
    p.style.strokeLinecap  = "round";
    p.style.strokeLinejoin = "round";
  });
  const edgeSel = [
    ".edgePath path", ".edgePaths path", "path.flowchart-link",
    "path.edge-thickness-normal", "path.transition", "g.edgePath > path",
  ].join(", ");
  svg.querySelectorAll(edgeSel).forEach((p) => {
    p.style.stroke      = EDGE_COLOR;
    p.style.strokeWidth = "1.5px";
  });

  // ── ④ Arrowhead markers ───────────────────────────────────────────────────
  svg.querySelectorAll("marker path, marker polygon").forEach((m) => {
    m.style.fill           = EDGE_COLOR;
    m.style.stroke         = EDGE_COLOR;
    m.style.strokeLinejoin = "round";
    m.style.strokeLinecap  = "round";
  });

  svg.querySelectorAll(".edgeLabel rect, .edgeLabel ellipse").forEach((r) => {
    r.style.fill   = "#f1f5f9";
    r.style.stroke = "none";
    if (r.tagName === "rect") { r.setAttribute("rx", "4"); r.setAttribute("ry", "4"); }
  });
  svg.querySelectorAll(".edgeLabel text, .edgeLabel tspan, .edgeLabel span").forEach((el) => {
    el.style.fill       = "#334155";
    el.style.color      = "#334155";
    el.style.fontSize   = "11.5px";
    el.style.fontWeight = "500";
  });

  // ── ⑥ Global font ─────────────────────────────────────────────────────────
  svg.querySelectorAll("text, tspan, .nodeLabel, .edgeLabel, foreignObject span, foreignObject div").forEach((el) => {
    el.style.fontFamily = FONT;
  });
}

function sanitizeMermaid(raw) {
  if (!raw || typeof raw !== "string") return "";
  let src = raw.trim();

  // 1 ─ Strip markdown code fences (```mermaid … ``` or ``` … ```)
  src = src.replace(/^```(?:mermaid)?[ \t]*\r?\n?/i, "").replace(/\r?\n?```[ \t]*$/m, "").trim();

  src = src.replace(/\["([^"]*?)"\]/g, (_, lbl) =>
    `["${lbl.replace(/[\r\n]+[ \t]*/g, " ").replace(/\s+/g, " ").trim()}"]`
  );

  // 2 ─ Discard any preamble before the diagram directive
  const srcLines = src.split("\n");
  const dirIdx   = srcLines.findIndex((l) => MERMAID_DIRECTIVE_RE.test(l.trimStart()));
  let lines = dirIdx > 0 ? srcLines.slice(dirIdx) : dirIdx === -1 ? ["flowchart TD", ...srcLines] : srcLines;

  // 3 ─ Normalise the directive to exactly "flowchart TD"
  //    graph TD / graph LR → flowchart TD  (backend validator requires flowchart TD)
  if (/^graph\s+/i.test(lines[0]?.trimStart() ?? "")) lines[0] = "flowchart TD";
  else if (!MERMAID_DIRECTIVE_RE.test(lines[0]?.trimStart() ?? "")) lines[0] = "flowchart TD";

  // 4 ─ Fix subgraph titles that lack double quotes
  lines = lines.map((line) => {
    const t = line.trimStart();
    if (!t.startsWith("subgraph")) return line;
    if (/^subgraph\s+"[^"]*"/.test(t)) return line; // already quoted
    const indent = line.slice(0, line.length - t.length);
    const titleMatch = t.match(/^subgraph\s+(.+)$/);
    if (!titleMatch) return line;
    const title = titleMatch[1].trim().replace(/^["']|["']$/g, "");
    return `${indent}subgraph "${title}"`;
  });

  // 5 ─ Fix banned tokens
  lines = lines.map((line) => {
    if (!BANNED_TOKENS.some((tok) => line.includes(tok))) return line;
    return line
      .replace(/\[GET\b/g,  '["GET"')
      .replace(/\[POST\b/g, '["POST"')
      .replace(/\[\(/g,     '["(')
      .replace(/\)\]/g,     '")"]')
      .replace(/]]/g,       '"]')
      .replace(/<--/g,      "---")
      .replace(/==>/g,      "-->")
      .replace(/:::/g,      "");
  });

  // 6 ─ Split chained arrows (A --> B --> C) into individual edge lines
  //    Backend validator: "Chained arrows not allowed" (count("-->") > 1)
  const expanded = [];
  for (const line of lines) {
    const t      = line.trimStart();
    const indent = line.slice(0, line.length - t.length);
    const skip   = !t || t.startsWith("%%") || t.startsWith("subgraph") ||
                   t === "end" || MERMAID_DIRECTIVE_RE.test(t) ||
                   t.startsWith("classDef") || t.startsWith("class ") ||
                   t.startsWith("style ")   || t.startsWith("linkStyle");
    if (!skip && (t.match(/-->/g) || []).length > 1 && !t.includes("|")) {
      // Plain chain without edge labels — safe to split
      const parts = t.split(/\s*-->\s*/);
      for (let i = 0; i < parts.length - 1; i++) {
        expanded.push(`${indent}${parts[i].trim()} --> ${parts[i + 1].trim()}`);
      }
    } else {
      expanded.push(line);
    }
  }
  lines = expanded;

  // 7 ─ Fix node IDs: spaces/dots/dashes → underscores; leading digit → N_ prefix
  lines = lines.map((line) => {
    const t = line.trimStart();
    const skip = !t || t.startsWith("%%") || t.startsWith("subgraph") ||
                 t === "end" || MERMAID_DIRECTIVE_RE.test(t) ||
                 t.startsWith("classDef") || t.startsWith("class ") ||
                 t.startsWith("style ")   || t.startsWith("linkStyle");
    if (skip) return line;
    // Replace IDs before a label bracket, e.g. "My Service[" → "My_Service["
    let fixed = line.replace(
      /([A-Za-z_][A-Za-z0-9 ._-]{0,40})(?=\s*\[)/g,
      (m) => m.trim().replace(/[ .-]+/g, "_"),
    );
    // Prefix numeric-start IDs
    fixed = fixed.replace(/(?<![A-Za-z0-9_])(\d[A-Za-z0-9_]*)(?=\s*\[)/g, "N_$1");
    return fixed;
  });

  // 8 ─ Clean all node labels: strip HTML, unescape entities, normalise whitespace
  lines = lines.map((line) =>
    line.replace(/\["([^"]+)"\]/g, (_, lbl) => `["${wrapMermaidLabel(lbl)}"]`),
  );

  // NOTE: classDef / class lines are intentionally kept. polishSVG reads them
  // from Mermaid's injected <style> block via parseClassDefPalettes() and maps
  // each AI colour to the nearest entry in our palette, so semantic node types
  // (securityRisk, sensitiveData, publicEndpoint…) get distinct colours.

  // 9 ─ Close any unclosed subgraph blocks
  let depth = 0;
  for (const line of lines) {
    const t = line.trimStart();
    if (t.startsWith("subgraph")) depth++;
    else if (t === "end" && depth > 0) depth--;
  }
  while (depth-- > 0) lines.push("end");

  // 10 ─ Cosmetic: collapse triple+ blank lines, strip ANSI, strip control chars
  return lines
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    // eslint-disable-next-line no-control-regex
    .replace(/\x1b\[[0-9;]*[mGKH]/g, "")
    // eslint-disable-next-line no-control-regex
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "")
    .trim();
}

// ── Mermaid initialisation (module-level singleton) ─────────────────────────
let _mermaidReady = false;
function ensureMermaid() {
  if (_mermaidReady) return;
  mermaid.initialize({
    startOnLoad: false,
    theme: "base",
    themeVariables: {
      background:            "transparent",
      primaryColor:          "#dbeafe",   // CAT_BLUE nodeFill
      primaryBorderColor:    "#2563eb",
      primaryTextColor:      "#0f172a",
      secondaryColor:        "#dcfce7",   // CAT_GREEN nodeFill
      secondaryBorderColor:  "#16a34a",
      secondaryTextColor:    "#0f172a",
      tertiaryColor:         "#f3e8ff",   // CAT_PURPLE nodeFill
      tertiaryBorderColor:   "#9333ea",
      tertiaryTextColor:     "#0f172a",
      mainBkg:               "#dbeafe",
      nodeBorder:            "#2563eb",
      clusterBkg:            "#f8fafc",
      clusterBorder:         "#cbd5e1",
      titleColor:            "#0f172a",
      lineColor:             "#64748b",
      edgeLabelBackground:   "#f1f5f9",
      textColor:             "#0f172a",
      // Sequence diagram — same neutral palette
      actorBkg:              "#dbeafe",
      actorBorder:           "#2563eb",
      actorTextColor:        "#0f172a",
      signalColor:           "#64748b",
      labelBoxBkgColor:      "#f1f5f9",
      labelBoxBorderColor:   "#cbd5e1",
      labelTextColor:        "#0f172a",
      loopTextColor:         "#0f172a",
      activationBorderColor: "#2563eb",
      activationBkgColor:    "#dbeafe",
      noteBorderColor:       "#cbd5e1",
      noteBkgColor:          "#f8fafc",
      noteTextColor:         "#0f172a",
    },
    flowchart: {
      curve:         "basis",   // smooth B-spline
      htmlLabels:    true,      // <foreignObject> HTML labels — avoids splitLineToFitWidth on long text
      useMaxWidth:   false,
      padding:       20,
      wrappingWidth: 200,
      nodeSpacing:   55,
      rankSpacing:   75,
    },
    sequence: { diagramMarginX: 30, diagramMarginY: 20, useMaxWidth: false },
    er:       { useMaxWidth: false },
    fontFamily:
      "ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif",
    fontSize: 13,
  });
  _mermaidReady = true;
}

/**
 * Self-contained Mermaid viewer — viewBox-based pan + zoom + fullscreen.
 *
 * Uses SVG viewBox for zoom/pan so the diagram stays VECTOR-CRISP at every
 * zoom level (CSS transform + will-change causes bitmap-scaling blur).
 */
function MermaidDiagram({ chart, rawSource }) {
  const outerRef   = useRef(null);  // fullscreen target
  const svgWrapRef = useRef(null);  // container where mermaid writes its SVG

  const [status,       setStatus]       = useState("idle");
  const [errMsg,       setErrMsg]       = useState("");
  const [dragging,     setDragging]     = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);

  // viewBox state — controls what portion of SVG coordinate space is visible.
  // Smaller w/h = zoomed in; larger = zoomed out.
  const [vb, setVb] = useState(null);
  const naturalSize = useRef({ w: 0, h: 0 });
  const isDragging  = useRef(false);
  const dragLast    = useRef({ x: 0, y: 0 });

  // ── Fit entire diagram in the visible area ──────────────────────────────
  const fitToScreen = useCallback(() => {
    const { w, h } = naturalSize.current;
    if (!w || !h) return;
    const pad = Math.max(w, h) * 0.04;
    setVb({ x: -pad, y: -pad, w: w + pad * 2, h: h + pad * 2 });
  }, []);

  // ── Render mermaid SVG ────────────────────────────────────────────────────
  useEffect(() => {
    ensureMermaid();
    if (!chart || !svgWrapRef.current) return;

    setStatus("rendering");
    setErrMsg("");

    const id = `mmd-${Math.random().toString(36).slice(2, 9)}`;
    mermaid
      .render(id, chart)
      .then(({ svg }) => {
        if (!svgWrapRef.current) return;
        svgWrapRef.current.innerHTML = svg;
        const svgEl = svgWrapRef.current.querySelector("svg");
        if (svgEl) {
          const attrW = parseFloat(svgEl.getAttribute("width"))  || 0;
          const attrH = parseFloat(svgEl.getAttribute("height")) || 0;
          const vbAttr = svgEl.getAttribute("viewBox");
          let vbW = 0, vbH = 0;
          if (vbAttr) {
            const parts = vbAttr.split(/[\s,]+/).map(Number);
            vbW = parts[2] || 0;
            vbH = parts[3] || 0;
          }
          const w = vbW || attrW || 800;
          const h = vbH || attrH || 600;
          naturalSize.current = { w, h };

          // SVG fills container; we control zoom/pan entirely through viewBox
          svgEl.setAttribute("width",  "100%");
          svgEl.setAttribute("height", "100%");
          svgEl.setAttribute("preserveAspectRatio", "xMidYMid meet");
          svgEl.style.cssText =
            "display:block;position:absolute;inset:0;max-width:none;pointer-events:none;";

          polishSVG(svgEl);

          const pad = Math.max(w, h) * 0.04;
          setVb({ x: -pad, y: -pad, w: w + pad * 2, h: h + pad * 2 });
        }
        setStatus("done");
      })
      .catch((err) => {
        setErrMsg(err?.message || String(err));
        setStatus("error");
      });
  }, [chart]);

  // ── Sync viewBox attribute whenever vb state changes ──────────────────────
  useEffect(() => {
    if (!vb) return;
    const svgEl = svgWrapRef.current?.querySelector("svg");
    if (svgEl) {
      svgEl.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    }
  }, [vb]);

  // ── Pinch-to-zoom only (ctrlKey distinguishes pinch from regular scroll) ─
  const handleWheel = useCallback((e) => {
    if (!e.ctrlKey) return; // ignore regular scroll; only handle trackpad pinch
    e.preventDefault();
    const el = svgWrapRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const fx = (e.clientX - rect.left) / rect.width;
    const fy = (e.clientY - rect.top)  / rect.height;
    const zoomIn = e.deltaY < 0;
    const factor = zoomIn ? 1 / 1.15 : 1.15;
    setVb((prev) => {
      if (!prev) return prev;
      const { w: natW, h: natH } = naturalSize.current;
      const newW = Math.max(natW * 0.05, Math.min(natW * 6, prev.w * factor));
      const newH = Math.max(natH * 0.05, Math.min(natH * 6, prev.h * factor));
      return {
        x: prev.x + (prev.w - newW) * fx,
        y: prev.y + (prev.h - newH) * fy,
        w: newW,
        h: newH,
      };
    });
  }, []);

  useEffect(() => {
    const el = svgWrapRef.current;
    if (!el) return;
    el.addEventListener("wheel", handleWheel, { passive: false });
    return () => el.removeEventListener("wheel", handleWheel);
  }, [handleWheel]);

  // ── Drag to pan (translate pixel deltas into SVG-coord deltas) ───────────
  const onMouseDown = useCallback((e) => {
    if (e.button !== 0) return;
    isDragging.current = true;
    dragLast.current   = { x: e.clientX, y: e.clientY };
    setDragging(true);
  }, []);

  const onMouseMove = useCallback((e) => {
    if (!isDragging.current) return;
    const el = svgWrapRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    setVb((prev) => {
      if (!prev) return prev;
      const dx = (e.clientX - dragLast.current.x) * (prev.w / rect.width);
      const dy = (e.clientY - dragLast.current.y) * (prev.h / rect.height);
      dragLast.current = { x: e.clientX, y: e.clientY };
      return { ...prev, x: prev.x - dx, y: prev.y - dy };
    });
  }, []);

  const onMouseUp = useCallback(() => {
    isDragging.current = false;
    setDragging(false);
  }, []);

  // ── Double-click: 2× zoom toward cursor ──────────────────────────────────
  const onDoubleClick = useCallback((e) => {
    const el = svgWrapRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const fx = (e.clientX - rect.left) / rect.width;
    const fy = (e.clientY - rect.top)  / rect.height;
    setVb((prev) => {
      if (!prev) return prev;
      const { w: natW, h: natH } = naturalSize.current;
      const newW = Math.max(natW * 0.05, prev.w / 2);
      const newH = Math.max(natH * 0.05, prev.h / 2);
      return {
        x: prev.x + (prev.w - newW) * fx,
        y: prev.y + (prev.h - newH) * fy,
        w: newW,
        h: newH,
      };
    });
  }, []);

  // ── Zoom buttons (centred on canvas midpoint) ────────────────────────────
  const zoomBy = useCallback((factor) => {
    setVb((prev) => {
      if (!prev) return prev;
      const { w: natW, h: natH } = naturalSize.current;
      const newW = Math.max(natW * 0.05, Math.min(natW * 6, prev.w / factor));
      const newH = Math.max(natH * 0.05, Math.min(natH * 6, prev.h / factor));
      return {
        x: prev.x + (prev.w - newW) * 0.5,
        y: prev.y + (prev.h - newH) * 0.5,
        w: newW,
        h: newH,
      };
    });
  }, []);

  // ── Fullscreen ───────────────────────────────────────────────────────────
  const toggleFullscreen = useCallback(() => {
    const el = outerRef.current;
    if (!el) return;
    if (!document.fullscreenElement) {
      (el.requestFullscreen?.bind(el) ?? el.webkitRequestFullscreen?.bind(el))?.();
    } else {
      (document.exitFullscreen?.bind(document) ?? document.webkitExitFullscreen?.bind(document))?.();
    }
  }, []);

  useEffect(() => {
    const onChange = () => {
      const fs = !!document.fullscreenElement;
      setIsFullscreen(fs);
      setTimeout(fitToScreen, 100);
    };
    document.addEventListener("fullscreenchange",       onChange);
    document.addEventListener("webkitfullscreenchange", onChange);
    return () => {
      document.removeEventListener("fullscreenchange",       onChange);
      document.removeEventListener("webkitfullscreenchange", onChange);
    };
  }, [fitToScreen]);

  // ── Zoom percentage (natural width / current viewBox width) ──────────────
  const zoomPct =
    vb && naturalSize.current.w
      ? Math.round((naturalSize.current.w / vb.w) * 100)
      : 100;

  return (
    <div
      ref={outerRef}
      className="relative rounded-md border border-border bg-[#0d1117] overflow-hidden select-none"
      style={{ height: isFullscreen ? "100dvh" : "600px" }}
    >
      {/* ── SVG container + mouse-event surface ── */}
      <div
        ref={svgWrapRef}
        className="absolute inset-0"
        style={{ cursor: dragging ? "grabbing" : "grab" }}
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={onMouseUp}
        onDoubleClick={onDoubleClick}
      />

      {/* Rendering spinner */}
      {status === "rendering" && (
        <div className="absolute inset-0 flex items-center justify-center pointer-events-none z-10">
          <div className="flex items-center gap-2 rounded-md bg-[#1c2128]/80 px-4 py-2.5 text-xs text-text-3 backdrop-blur">
            <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
            </svg>
            Rendering diagram…
          </div>
        </div>
      )}

      {/* Error state */}
      {status === "error" && (
        <div className="absolute inset-0 overflow-auto p-6 z-10">
          <div className="rounded-sm border border-red-500/30 bg-red-500/5 p-5 text-xs max-w-3xl mx-auto">
            <p className="font-semibold text-red-400 mb-1">Render failed after auto-fix</p>
            <p className="text-red-300/70 mb-3 font-mono break-all">{errMsg}</p>
            <p className="text-text-3 mb-1.5">Normalised source attempted:</p>
            <pre className="overflow-x-auto text-text-2 whitespace-pre-wrap bg-bg rounded-sm p-3 mb-3 text-[11px] leading-relaxed">{chart}</pre>
            {rawSource && rawSource !== chart && (
              <>
                <p className="text-text-3 mb-1.5">Original AI output:</p>
                <pre className="overflow-x-auto text-text-2 whitespace-pre-wrap bg-bg rounded-sm p-3 text-[11px] leading-relaxed">{rawSource}</pre>
              </>
            )}
          </div>
        </div>
      )}

      {/* ── Floating controls (bottom-right) ── */}
      {(status === "done" || status === "rendering") && (
        <div
          className="absolute bottom-4 right-4 z-20 flex flex-col gap-1.5"
          onMouseDown={(e) => e.stopPropagation()}
        >
          {/* Zoom strip */}
          <div className="flex items-center rounded-lg border border-white/10 bg-[#0d1117]/90 backdrop-blur-sm overflow-hidden shadow-lg">
            <button
              onClick={() => zoomBy(0.8)}
              title="Zoom out  (scroll down)"
              className="flex items-center justify-center w-8 h-8 text-[#8b949e] hover:text-[#e6edf3] hover:bg-white/5 transition-colors text-base font-light"
            >
              −
            </button>
            <button
              onClick={fitToScreen}
              title="Click to fit diagram"
              className="min-w-[48px] h-8 px-1 text-center text-[11px] font-mono text-[#e6edf3] hover:bg-white/5 transition-colors border-x border-white/10"
            >
              {zoomPct}%
            </button>
            <button
              onClick={() => zoomBy(1.25)}
              title="Zoom in  (scroll up)"
              className="flex items-center justify-center w-8 h-8 text-[#8b949e] hover:text-[#e6edf3] hover:bg-white/5 transition-colors text-base font-light"
            >
              +
            </button>
          </div>

          {/* Fit + Fullscreen strip */}
          <div className="flex items-center rounded-lg border border-white/10 bg-[#0d1117]/90 backdrop-blur-sm overflow-hidden shadow-lg">
            <button
              onClick={fitToScreen}
              title="Fit to screen"
              className="flex items-center gap-1.5 h-8 px-3 text-[11px] text-[#8b949e] hover:text-[#e6edf3] hover:bg-white/5 transition-colors border-r border-white/10"
            >
              <ScanSearch size={13} /> Fit
            </button>
            <button
              onClick={toggleFullscreen}
              title={isFullscreen ? "Exit fullscreen  (Esc)" : "Fullscreen"}
              className="flex items-center justify-center w-8 h-8 text-[#8b949e] hover:text-[#e6edf3] hover:bg-white/5 transition-colors"
            >
              {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            </button>
          </div>

          {/* Hint */}
          {zoomPct <= 110 && status === "done" && !isFullscreen && (
            <p className="text-center text-[10px] text-[#6e7681]">
              pinch to zoom · drag to pan
            </p>
          )}
        </div>
      )}
    </div>
  );
}

// ── PR Analysis status helpers ────────────────────────────────────────────────

const PR_STATUS = {
  NOT_RUN: "not_run",
  PENDING_BASELINE: "pending_baseline",
  IN_PROGRESS: "in_progress",
  COMPLETED: "completed",
  COMPLETED_WITH_WARNINGS: "completed_with_warnings",
  FAILED: "failed",
  OUTDATED: "outdated",
  MERGED: "merged",
  DISCARDED: "discarded",
};

const ACTIVE_PR_STATUSES = new Set([PR_STATUS.PENDING_BASELINE, PR_STATUS.IN_PROGRESS]);
const TERMINAL_ANALYZED_STATUSES = new Set([
  PR_STATUS.COMPLETED,
  PR_STATUS.COMPLETED_WITH_WARNINGS,
  PR_STATUS.MERGED,
]);

function prNeedsReview(status, analysisQuality, artifactPresent) {
  return (
    analysisQuality === "degraded"
    || status === PR_STATUS.COMPLETED_WITH_WARNINGS
    || (status === PR_STATUS.COMPLETED && artifactPresent === false)
  );
}

function PRStatusBadge({ status, analysisQuality, artifactPresent }) {
  if (prNeedsReview(status, analysisQuality, artifactPresent)) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-medium bg-amber-500/15 text-amber-400 border border-amber-500/30">
        Needs Review
      </span>
    );
  }
  const configs = {
    [PR_STATUS.NOT_RUN]:           { label: "Not Run",           cls: "bg-surface-2 text-text-3",                    pulse: false },
    [PR_STATUS.PENDING_BASELINE]:  { label: "Building Baseline", cls: "bg-indigo-500/15 text-indigo-400 border border-indigo-500/30",  pulse: true  },
    [PR_STATUS.IN_PROGRESS]:       { label: "Analyzing",         cls: "bg-amber-500/15 text-amber-400 border border-amber/30",  pulse: true  },
    [PR_STATUS.COMPLETED]:         { label: "Completed",         cls: "bg-emerald-500/15 text-emerald-400",          pulse: false },
    [PR_STATUS.COMPLETED_WITH_WARNINGS]: { label: "Needs Review", cls: "bg-amber-500/15 text-amber-400 border border-amber-500/30", pulse: false },
    [PR_STATUS.FAILED]:            { label: "Failed",            cls: "bg-red-500/15 text-red-400",                  pulse: false },
    [PR_STATUS.OUTDATED]:          { label: "Outdated",          cls: "bg-orange-500/15 text-orange-400 border border-orange-500/30", pulse: false },
    [PR_STATUS.MERGED]:            { label: "Merged",            cls: "bg-purple-500/15 text-purple-400",            pulse: false },
    [PR_STATUS.DISCARDED]:         { label: "Discarded",         cls: "bg-surface-2 text-text-3",                    pulse: false },
  };
  const cfg = configs[status] || { label: status || "Unknown", cls: "bg-surface-2 text-text-3", pulse: false };
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-medium ${cfg.cls}`}>
      {cfg.pulse && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
      {cfg.label}
    </span>
  );
}

function prStatusKeyFromPoll(p) {
  const repo = p.repo_full_name ?? "";
  return repo ? `${repo}:${p.pr_number}` : String(p.pr_number);
}

function toastForPRTerminalTransition(p) {
  const num = p.pr_number;
  if (p.status === PR_STATUS.FAILED) {
    showToast(p.error_message || `PR #${num} analysis failed`, "error");
    return;
  }
  if (prNeedsReview(p.status, p.analysis_quality, p.artifact_present)) {
    showToast(`PR #${num} analysis finished — manual review required`, "warning");
    return;
  }
  const action = p.recommendation_action;
  if (action === "approve") {
    showToast(`PR #${num} analysis complete — no new vulnerabilities`, "success");
  } else if (action === "review" || action === "escalate") {
    showToast(`PR #${num} analysis complete — review required`, "warning");
  } else {
    showToast(`PR #${num} analysis complete`, "success");
  }
}

// ── PR polling constants ──────────────────────────────────────────────────────
const PR_POLL_INTERVAL_MS = 5000;
const BASELINE_POLL_INTERVAL_MS = 8000;
const MAX_POLL_ERRORS = 3;

function getPRPollStorageKey(projectId) { return `ct_pr_poll_${projectId}`; }
function getBaselinePollStorageKey(projectId) { return `ct_analysis_${projectId}`; }
function getBaselineJobIdStorageKey(projectId) { return `ct_analysis_job_${projectId}`; }

export default function ProjectDetailPage() {
  const { projectId } = useParams();
  const nav = useNavigate();
  const { data: project, loading, error, refetch } = useAPI(
    () => projectAnalysisAPI.getProject(projectId),
    [projectId],
  );
  const { data: configs, loading: configsLoading, refetch: refetchConfigs } = useAPI(
    () => projectAnalysisAPI.listRuntimeConfigs(projectId).catch(() => []),
    [projectId],
  );
  const { data: latestBaselineData, loading: resultLoading, refetch: refetchBaseline } = useAPI(
    () => projectAnalysisAPI.getLatestBaseline(projectId).catch(() => null),
    [projectId],
  );
  const { data: prSummaryData, loading: prSummaryLoading, refetch: refetchPRSummary } = useAPI(
    () => projectAnalysisAPI.getPRAnalysisSummary(projectId).catch(() => null),
    [projectId],
  );
  const { data: prListData, loading: prListLoading, refetch: refetchPRList } = useAPI(
    () => projectAnalysisAPI.listPRAnalysisPRs(projectId, { page_size: 20 }).catch(() => null),
    [projectId],
  );
  // New: PR analysis runs (lifecycle tracking, DB-backed fallback)
  const { data: prRunsData, loading: prRunsLoading, refetch: refetchPRRuns } = useAPI(
    () => projectAnalysisAPI.listPRs(projectId).catch(() => null),
    [projectId],
  );
  // Live PRs: fetched directly from the connected VCS plugin (GitHub/Azure/etc.)
  // Falls back gracefully when no VCS is configured.
  const { data: livePRData, loading: livePRLoading, refetch: refetchLivePRs } = useAPI(
    () => projectAnalysisAPI.listLivePRs(projectId).catch(() => null),
    [projectId],
  );

  const { hasPermission, orgContext } = usePermissionContext();
  const canWrite = hasPermission("projects:write");
  const orgId = orgContext?.orgId;

  const {
    environments: allEnvs,
    loading:  envsLoading,
    saving:   envsSaving,
    addEnvironment,
    removeEnvironment,
  } = useEnvironments(orgId);
  const [tab, setTab] = useState("overview");

  // Delete project
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // PR analysis trigger state (per PR)
  const [triggeringPR, setTriggeringPR] = useState(null); // composite key being triggered
  // Optimistic status overrides: Map<repo:prNumber, status> — cleared on refetch
  const [optimisticPRStatuses, setOptimisticPRStatuses] = useState({});

  // Composite key for a PR — prevents cross-repo and cross-project collisions.
  const prKey = (pr) => {
    const repo = pr?.repo_full_name ?? pr?.analysis_run?.repo_full_name ?? "";
    const num = pr?.number ?? pr?.pr_number ?? 0;
    return repo ? `${repo}:${num}` : String(num);
  };

  // Derived data
  const configList = configs?.configs || configs || [];
  const baseline = latestBaselineData?.baseline || null;
  const prRuns = prRunsData?.prs || [];
  const computedPRInProgress = prRuns.filter((r) => ACTIVE_PR_STATUSES.has(r.status)).length;
  const prInProgressCount = prRuns.length > 0
    ? computedPRInProgress
    : Number(project?.pr_in_progress_count || 0);
  const prTotalCount = prRuns.length > 0
    ? prRuns.length
    : Number(project?.pr_total_count || 0);
  // True whenever any PR analysis is in flight — covers both the instant after
  // triggering (optimistic) and the confirmed DB state (prInProgressCount).
  const anyPRRunning = Object.keys(optimisticPRStatuses).length > 0 || prInProgressCount > 0;
  const projectTabs = React.useMemo(
    () =>
      PROJECT_TABS.filter((tabDef) => VITE_PRS_PROJECT_TAB_ENABLED || tabDef.id !== "readiness").map((tabDef) => {
        if (tabDef.id !== "pr-analytics") return tabDef;
        if (prInProgressCount <= 0) return tabDef;
        return {
          ...tabDef,
          label: (
            <span className="inline-flex items-center gap-1.5">
              PR Analytics
              <span className="inline-flex items-center gap-1 rounded-full border border-amber/30 bg-amber/10 px-1.5 py-0.5 text-[10px] font-semibold text-amber">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber" />
                {prInProgressCount}/{prTotalCount || prInProgressCount}
              </span>
            </span>
          ),
        };
      }),
    [prInProgressCount, prTotalCount],
  );
  // livePRs: use live VCS data when available, else fall back to DB-tracked runs
  const livePRs = livePRData?.prs ?? null;
  const livePRsConfigured = livePRData?.vcs_configured ?? false;

  // ── Baseline analysis polling ──────────────────────────────────────────────
  // Tracks whether the user triggered a baseline run from this page.
  // Detects completion by comparing baseline.version (not just existence).
  const _baselineStorageKey = getBaselinePollStorageKey(projectId);
  const _autofixStorageKey = `ct_autofix_${projectId}`;
  const [running, setRunning] = useState(false);
  const autofixRunningRef = useRef(false);
  const [autofixRunning, setAutofixRunning] = useState(
    () => sessionStorage.getItem(_autofixStorageKey) === "running",
  );
  const [autofixJobId, setAutofixJobId] = useState(
    () => sessionStorage.getItem(`${_autofixStorageKey}_job`) || null,
  );
  const [analysisStatus, setAnalysisStatus] = useState(
    () => sessionStorage.getItem(_baselineStorageKey) ?? null,
  );
  const [baselineVersionAtStart, setBaselineVersionAtStart] = useState(null);

  // Reset PR optimistic state when navigating between projects
  useEffect(() => {
    setOptimisticPRStatuses({});
    setTriggeringPR(null);
    // Note: useAPI hook data (prRuns, livePRs) will refresh via their own
    // refetch triggers when projectId changes — no manual clear needed here.
  }, [projectId]);

  // Sync status → sessionStorage
  useEffect(() => {
    if (analysisStatus === "running") {
      sessionStorage.setItem(_baselineStorageKey, "running");
    } else {
      sessionStorage.removeItem(_baselineStorageKey);
    }
  }, [analysisStatus, _baselineStorageKey]);

  // Immediate resolution on mount — if baseline appeared while away
  useEffect(() => {
    if (analysisStatus === "running" && !resultLoading && baseline) {
      const savedVersion = parseInt(sessionStorage.getItem(`${_baselineStorageKey}_v`) || "0", 10);
      if (!savedVersion || baseline.version > savedVersion) {
        setAnalysisStatus("done");
      }
    }
  }, [analysisStatus, baseline, resultLoading, _baselineStorageKey]);

  // On mount: if "running" is stored but the run already finished (success or fail),
  // resolve immediately so we never show a stale "in-progress" spinner.
  useEffect(() => {
    if (analysisStatus !== "running") return;
    let cancelled = false;
    const jobId = sessionStorage.getItem(getBaselineJobIdStorageKey(projectId));

    if (jobId) {
      // We know the exact job — check its status directly
      projectAnalysisAPI.getBaselineRunStatus(projectId, jobId)
        .then((runStatus) => {
          if (cancelled) return;
          if (runStatus?.state === "FAILED") {
            sessionStorage.removeItem(getBaselineJobIdStorageKey(projectId));
            setAnalysisStatus("error");
          } else if (runStatus?.state === "SUCCESS") {
            sessionStorage.removeItem(getBaselineJobIdStorageKey(projectId));
            setAnalysisStatus("done");
          }
          // STARTED / PENDING / UNKNOWN → let the interval loop handle it
        })
        .catch(() => { /* network error — ignore, interval will retry */ });
    } else {
      // No job_id stored (old stuck state from before this fix).
      // Check the most recent baseline run via listRuns to see if it failed.
      projectAnalysisAPI.listRuns(projectId, { category: "baseline", limit: 1, sort: "created_at_desc" })
        .then((resp) => {
          const latestRun = resp?.runs?.[0];
          if (cancelled) return;
          if (!latestRun) return;
          const st = latestRun.status;
          if (st === "failed") {
            setAnalysisStatus("error");
          } else if (st === "completed") {
            setAnalysisStatus("done");
          }
          // in_progress / pending → let the interval loop handle it
        })
        .catch(() => { /* ignore */ });
    }

    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]); // intentionally runs once on mount only

  // Active polling — detects NEW baseline version OR failure via /run/status
  useEffect(() => {
    if (analysisStatus !== "running") return;
    const startVersion = baselineVersionAtStart ?? (baseline?.version ?? 0);
    const jobId = sessionStorage.getItem(getBaselineJobIdStorageKey(projectId));
    let baselineErrorStreak = 0;
    const id = setInterval(async () => {
      try {
        // Check run status first — gives us a definitive FAILED signal
        if (jobId) {
          try {
            const runStatus = await projectAnalysisAPI.getBaselineRunStatus(projectId, jobId);
            if (runStatus?.state === "FAILED") {
              clearInterval(id);
              sessionStorage.removeItem(getBaselineJobIdStorageKey(projectId));
              setAnalysisStatus("error");
              showToast(runStatus.message || "Analysis failed", "error");
              return;
            }
            if (runStatus?.state === "SUCCESS") {
              await refetchBaseline({ silent: true, clearError: false });
              clearInterval(id);
              sessionStorage.removeItem(getBaselineJobIdStorageKey(projectId));
              setAnalysisStatus("done");
              showToast("Analysis complete — results ready", "success");
              return;
            }
          } catch (_runErr) {
            // /run/status check failed — fall through to baseline version check
          }
        }

        const res = await projectAnalysisAPI.getLatestBaseline(projectId);
        const newVersion = res?.baseline?.version ?? 0;
        baselineErrorStreak = 0;
        if (newVersion > startVersion) {
          await refetchBaseline({ silent: true, clearError: false });
          setAnalysisStatus("done");
          showToast("Analysis complete — results ready", "success");
        }
      } catch (_) {
        baselineErrorStreak += 1;
        if (baselineErrorStreak >= MAX_POLL_ERRORS) {
          clearInterval(id);
          setAnalysisStatus("error");
          showToast("Stopped baseline polling after repeated errors", "warning");
        }
      }
    }, BASELINE_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [analysisStatus, projectId, refetchBaseline, baselineVersionAtStart, baseline]);

  // ── AutoFix polling ───────────────────────────────────────────────────────
  useEffect(() => {
    if (!autofixRunning || !autofixJobId) return;
    let errorStreak = 0;
    const id = setInterval(async () => {
      try {
        const res = await projectAnalysisAPI.getAutofixStatus(projectId, autofixJobId);
        errorStreak = 0;
        const state = res?.state || res?.status;
        if (state === "SUCCESS" || state === "completed") {
          setAutofixRunning(false);
          autofixRunningRef.current = false;
          sessionStorage.removeItem(_autofixStorageKey);
          sessionStorage.removeItem(`${_autofixStorageKey}_job`);
          const summary = res?.result?.autofix_summary || res?.result;
          const total = summary?.total_findings ?? res?.result?.total_findings;
          showToast(
            total != null
              ? `AutoFix complete — processed ${total} finding(s)`
              : "AutoFix complete",
            "success",
          );
        } else if (state === "FAILURE" || state === "failed") {
          setAutofixRunning(false);
          autofixRunningRef.current = false;
          sessionStorage.removeItem(_autofixStorageKey);
          sessionStorage.removeItem(`${_autofixStorageKey}_job`);
          showToast(res?.message || "AutoFix failed", "error");
        }
      } catch (_) {
        errorStreak += 1;
        if (errorStreak >= MAX_POLL_ERRORS) {
          setAutofixRunning(false);
          autofixRunningRef.current = false;
          sessionStorage.removeItem(_autofixStorageKey);
          sessionStorage.removeItem(`${_autofixStorageKey}_job`);
          showToast("Lost connection while polling AutoFix status", "error");
        }
      }
    }, BASELINE_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [autofixRunning, autofixJobId, projectId, _autofixStorageKey]);

  // ── PR analysis polling ────────────────────────────────────────────────────
  // Polls /prs/status every 5s when any PR analysis is in flight.
  // Matches the document-processing pattern: sessionStorage resume on mount.
  const prPollRef = useRef(null);
  const prPollInFlightRef = useRef(false);
  const prPollErrorStreakRef = useRef(0);
  // Synchronous guard: set before await so a second click in the same tick is
  // blocked even before React commits the running state update.
  const runningRef = useRef(false);
  const _prPollStorageKey = getPRPollStorageKey(projectId);
  const prStatusSnapshotRef = useRef({});

  const stopPRPolling = useCallback(() => {
    if (prPollRef.current) {
      clearInterval(prPollRef.current);
      prPollRef.current = null;
    }
    prPollInFlightRef.current = false;
    prPollErrorStreakRef.current = 0;
  }, []);

  const startPRPolling = useCallback(() => {
    stopPRPolling();
    sessionStorage.setItem(_prPollStorageKey, "active");
    // Seed snapshot so we only toast PRs that transition active → terminal during this session.
    const seed = {};
    for (const r of prRuns) {
      if (ACTIVE_PR_STATUSES.has(r.status)) {
        const repo = r.repo_full_name ?? "";
        seed[repo ? `${repo}:${r.pr_number}` : String(r.pr_number)] = r.status;
      }
    }
    for (const key of Object.keys(optimisticPRStatuses)) {
      seed[key] = optimisticPRStatuses[key];
    }
    prStatusSnapshotRef.current = seed;

    prPollRef.current = setInterval(async () => {
      if (prPollInFlightRef.current) return;
      prPollInFlightRef.current = true;
      try {
        const status = await projectAnalysisAPI.getPRsStatus(projectId);
        prPollErrorStreakRef.current = 0;
        if (status?.prs) {
          const prev = prStatusSnapshotRef.current;
          const nextSnapshot = { ...prev };
          for (const p of status.prs) {
            const key = prStatusKeyFromPoll(p);
            const wasActive = ACTIVE_PR_STATUSES.has(prev[key]);
            const nowActive = ACTIVE_PR_STATUSES.has(p.status);
            if (wasActive && !nowActive) {
              toastForPRTerminalTransition(p);
            }
            nextSnapshot[key] = p.status;
          }
          prStatusSnapshotRef.current = nextSnapshot;

          await refetchPRRuns({ silent: true, clearError: false });
          const activePRKeys = new Set(
            status.prs
              .filter((p) => ACTIVE_PR_STATUSES.has(p.status))
              .map((p) => prStatusKeyFromPoll(p)),
          );
          setOptimisticPRStatuses((prevStatuses) => {
            if (!Object.keys(prevStatuses).length) return prevStatuses;
            const next = { ...prevStatuses };
            let changed = false;
            for (const key of Object.keys(next)) {
              if (!activePRKeys.has(key)) {
                delete next[key];
                changed = true;
              }
            }
            return changed ? next : prevStatuses;
          });
        }
        if (!status?.any_in_progress) {
          stopPRPolling();
          sessionStorage.removeItem(_prPollStorageKey);
          await Promise.all([
            refetchPRRuns({ silent: true, clearError: false }),
            refetchPRList({ silent: true, clearError: false }),
            refetchLivePRs({ silent: true, clearError: false }),
            refetchPRSummary({ silent: true, clearError: false }),
          ]);
          setOptimisticPRStatuses({});
          prStatusSnapshotRef.current = {};
        }
      } catch (_) {
        prPollErrorStreakRef.current += 1;
        if (prPollErrorStreakRef.current >= MAX_POLL_ERRORS) {
          stopPRPolling();
          sessionStorage.removeItem(_prPollStorageKey);
          showToast("Stopped PR polling after repeated errors", "warning");
        }
      } finally {
        prPollInFlightRef.current = false;
      }
    }, PR_POLL_INTERVAL_MS);
  }, [projectId, stopPRPolling, refetchPRRuns, refetchPRList, refetchLivePRs, refetchPRSummary, _prPollStorageKey, prRuns, optimisticPRStatuses]);

  // Resume PR polling on mount if sessionStorage says it was active
  useEffect(() => {
    const saved = sessionStorage.getItem(_prPollStorageKey);
    if (saved === "active") {
      startPRPolling();
    }
    return stopPRPolling;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // Auto-start polling when prRuns shows active jobs
  useEffect(() => {
    const anyActive = prRuns.some((r) => ACTIVE_PR_STATUSES.has(r.status));
    if (anyActive && !prPollRef.current) {
      startPRPolling();
    } else if (!anyActive && prPollRef.current) {
      stopPRPolling();
      sessionStorage.removeItem(_prPollStorageKey);
    }
  }, [prRuns, startPRPolling, stopPRPolling, _prPollStorageKey]);

  // Inline edit title / description / environment
  const [editingTitle, setEditingTitle] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editingDesc, setEditingDesc] = useState(false);
  const [editDesc, setEditDesc] = useState("");
  const [savingMeta, setSavingMeta] = useState(false);
  const [savingEnv, setSavingEnv] = useState(false);

  // Document upload — each entry is { file: File, hash: string, isDuplicate: boolean }
  const [uploadFiles, setUploadFiles] = useState([]);
  const [uploadResetKey, setUploadResetKey] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [docType, setDocType] = useState("Config");
  // Upload progress — same pattern as SettingsDocumentsPage
  const [uploadQueue, setUploadQueue] = useState([]);
  const [uploadTotal, setUploadTotal] = useState(0);
  const [uploadDone, setUploadDone] = useState(0);

  // Link form
  const [linkUrl, setLinkUrl] = useState("");
  const [linkName, setLinkName] = useState("");
  const [showLinkForm, setShowLinkForm] = useState(false);

  // Add repos modal
  const [addRepoOpen, setAddRepoOpen] = useState(false);
  const [availableRepos, setAvailableRepos] = useState([]);
  const [loadingAvail, setLoadingAvail] = useState(false);
  const [selectedNewRepos, setSelectedNewRepos] = useState([]);
  const [vcsUnavailable, setVcsUnavailable] = useState(false);
  const [savingRepos, setSavingRepos] = useState(false);
  const [repoSearch, setRepoSearch] = useState("");
  const [repoToRemove, setRepoToRemove] = useState(null); // { id, name } — pending removal confirm

  // Branch editing
  const [editingBranchId, setEditingBranchId] = useState(null);
  const [editBranchValue, setEditBranchValue] = useState("");

  // Threat findings list state
  const [threatSearch, setThreatSearch] = useState("");
  const [collapsedSeverities, setCollapsedSeverities] = useState(new Set());
  const [expandedFindings, setExpandedFindings] = useState(new Set());

  // PR Analytics — expanded assessment rows and their loaded findings
  const [expandedPRAssessments, setExpandedPRAssessments] = useState(new Set());
  const [prAssessmentFindings, setPRAssessmentFindings] = useState({});
  const [prAssessmentLoading, setPRAssessmentLoading] = useState({});
  const togglePRAssessment = React.useCallback(async (prNumber) => {
    setExpandedPRAssessments((prev) => {
      const next = new Set(prev);
      if (next.has(prNumber)) { next.delete(prNumber); return next; }
      next.add(prNumber);
      return next;
    });
    if (!prAssessmentFindings[prNumber]) {
      setPRAssessmentLoading((prev) => ({ ...prev, [prNumber]: true }));
      try {
        const res = await projectAnalysisAPI.getPRAnalysis(projectId, prNumber);
        const assessment = res?.assessment || {};
        setPRAssessmentFindings((prev) => ({
          ...prev,
          [prNumber]: {
            findings: assessment.findings || [],
            modified_findings: assessment.modified_findings || [],
            mitigated_findings: assessment.mitigated_findings || [],
          },
        }));
      } catch {
        setPRAssessmentFindings((prev) => ({ ...prev, [prNumber]: { findings: [], modified_findings: [], mitigated_findings: [] } }));
      } finally {
        setPRAssessmentLoading((prev) => ({ ...prev, [prNumber]: false }));
      }
    }
  }, [prAssessmentFindings, projectId]);

  // Architecture diagram
  const [diagramCopied, setDiagramCopied] = useState(false);
  const [showDiagramSource, setShowDiagramSource] = useState(false);
  const [diagramSourceView, setDiagramSourceView] = useState("normalized"); // "normalized" | "original"

  // Pre-process the AI-generated Mermaid once per baseline change.
  // sanitizeMermaid fixes the most common Claude SDK output quirks so the
  // renderer gets clean input; the raw string is preserved for display.
  const { normalizedChart, wasNormalized } = React.useMemo(() => {
    const raw = baseline?.architecture_mermaid ?? "";
    if (!raw) return { normalizedChart: "", wasNormalized: false };
    const normalized = sanitizeMermaid(raw);
    return { normalizedChart: normalized, wasNormalized: normalized !== raw.trim() };
  }, [baseline?.architecture_mermaid]);

  const copyDiagramSource = useCallback(async () => {
    const raw  = baseline?.architecture_mermaid ?? "";
    const text = diagramSourceView === "original" ? raw : normalizedChart;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setDiagramCopied(true);
      setTimeout(() => setDiagramCopied(false), 2000);
    } catch (_) {
      /* clipboard not available */
    }
  }, [baseline, normalizedChart, diagramSourceView]);

  function toggleFinding(globalIdx) {
    setExpandedFindings((prev) => {
      const next = new Set(prev);
      if (next.has(globalIdx)) next.delete(globalIdx);
      else next.add(globalIdx);
      return next;
    });
  }

  function toggleSeverityGroup(key) {
    setCollapsedSeverities((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  // ---- Handlers ----

  async function handleRun() {
    // Guard against duplicate clicks from any Run Analysis button on the page.
    // runningRef is checked first because it updates synchronously, preventing
    // a second invocation that fires before React commits the running state update.
    if (runningRef.current || running || analysisStatus === "running") return;
    runningRef.current = true;
    setRunning(true);
    try {
      const runResp = await projectAnalysisAPI.run(projectId);
      // Persist job_id so the polling loop can detect failures via /run/status
      if (runResp?.job_id) {
        sessionStorage.setItem(getBaselineJobIdStorageKey(projectId), runResp.job_id);
      }
      showToast("Analysis queued — results will appear automatically", "success");
      // Remember current baseline version so polling detects a NEW version (not just any)
      setBaselineVersionAtStart(baseline?.version ?? 0);
      sessionStorage.setItem(`${_baselineStorageKey}_v`, String(baseline?.version ?? 0));
      setAnalysisStatus("running");
    } catch (err) {
      const httpStatus = err?.response?.status ?? err?.status;
      if (httpStatus === 409) {
        showToast("Analysis is already running for this project", "info");
        setAnalysisStatus("running");
      } else {
        showToast(err.message || "Failed to start analysis", "error");
        setAnalysisStatus(null);
      }
    } finally {
      runningRef.current = false;
      setRunning(false);
    }
  }

  async function handleAutofix() {
    if (autofixRunningRef.current || autofixRunning) return;
    if (!baseline?.finding_count) {
      showToast("Run analysis first — no findings available for AutoFix", "info");
      return;
    }
    autofixRunningRef.current = true;
    setAutofixRunning(true);
    try {
      const res = await projectAnalysisAPI.triggerAutofix(projectId);
      const jobId = res?.job_id;
      if (jobId) {
        setAutofixJobId(jobId);
        sessionStorage.setItem(_autofixStorageKey, "running");
        sessionStorage.setItem(`${_autofixStorageKey}_job`, jobId);
      }
      showToast("AutoFix queued — check Slack for Tier 2 actions", "success");
    } catch (err) {
      const httpStatus = err?.response?.status ?? err?.status;
      if (httpStatus === 409) {
        showToast("AutoFix is already running for this project", "info");
      } else {
        showToast(err.message || "Failed to start AutoFix", "error");
        setAutofixRunning(false);
        autofixRunningRef.current = false;
      }
    }
  }

  async function handleTriggerPRAnalysis(pr) {
    // `pr` may come from either the live VCS source or a DB-tracked run.
    // Normalise the fields so the trigger payload is always consistent.
    const prNumber = pr.number ?? pr.pr_number;
    const key = prKey(pr);
    setTriggeringPR(key);
    // Optimistic update: immediately show this PR as pending_baseline so
    // the UI does not flash to "not running" before the refetch arrives.
    setOptimisticPRStatuses((prev) => ({ ...prev, [key]: "pending_baseline" }));
    try {
      await projectAnalysisAPI.triggerPRAnalysis(projectId, prNumber, {
        repo_full_name: pr.repo_full_name,
        pr_url: pr.html_url ?? pr.pr_url,
        pr_title: pr.title ?? pr.pr_title,
        pr_author: pr.author ?? pr.pr_author,
        base_branch: pr.base_branch || "main",
        // Prefer the freshest commit SHA
        head_sha: pr.head_sha ?? pr.analysis_run?.latest_head_sha ?? pr.analysis_run?.head_sha,
      });
      showToast(`PR #${prNumber} analysis queued`, "success");
      await Promise.all([refetchPRRuns({ silent: true }), refetchLivePRs({ silent: true })]);
      startPRPolling();
    } catch (err) {
      // On failure, remove the optimistic status so the PR reverts to its real state
      setOptimisticPRStatuses((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      showToast(err.message || `Failed to start analysis for PR #${prNumber}`, "error");
    } finally {
      setTriggeringPR(null);
      // Optimistic status is intentionally NOT cleared here to avoid a race
      // between the refetch state update and the React render cycle. It is
      // cleared by the polling callback once the server confirms the status.
    }
  }

  async function handleDelete() {
    setDeleting(true);
    try {
      await projectAnalysisAPI.deleteProject(projectId);
      showToast("Project deleted", "success");
      nav("/projects", { replace: true });
    } catch (err) {
      showToast(err.message || "Failed to delete", "error");
    } finally {
      setDeleting(false);
    }
  }

  async function saveTitle() {
    setSavingMeta(true);
    try {
      await projectAnalysisAPI.updateProject(projectId, { name: editTitle.trim() });
      showToast("Title updated", "success");
      setEditingTitle(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update title", "error");
    } finally {
      setSavingMeta(false);
    }
  }

  async function saveDescription() {
    setSavingMeta(true);
    try {
      await projectAnalysisAPI.updateProject(projectId, { description: editDesc.trim() });
      showToast("Description updated", "success");
      setEditingDesc(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update description", "error");
    } finally {
      setSavingMeta(false);
    }
  }

  async function saveEnvironment(value) {
    setSavingEnv(true);
    try {
      await projectAnalysisAPI.updateProject(projectId, { environment: value || "" });
      showToast("Environment updated", "success");
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update environment", "error");
    } finally {
      setSavingEnv(false);
    }
  }

  // --- Repos ---

  async function openAddRepos() {
    setAddRepoOpen(true);
    setLoadingAvail(true);
    setSelectedNewRepos([]);
    setVcsUnavailable(false);
    setRepoSearch("");
    try {
      const res = await pluginAPI.listRepos("github");
      const ghRepos = res?.repositories || res || [];
      setAvailableRepos(ghRepos);
    } catch (err) {
      setAvailableRepos([]);
      // 503 = VCS integration not connected; 401 = platform auth (shouldn't happen here)
      if (err?.status === 503 || err?.status === 401) {
        setVcsUnavailable(true);
      }
    } finally {
      setLoadingAvail(false);
    }
  }

  function toggleNewRepo(repo) {
    setSelectedNewRepos((prev) => {
      const key = repo.full_name || repo.name;
      return prev.find((r) => (r.full_name || r.name) === key)
        ? prev.filter((r) => (r.full_name || r.name) !== key)
        : [...prev, repo];
    });
  }

  async function handleSaveRepos() {
    setSavingRepos(true);
    try {
      const existingRepos = (project?.repositories || []).map((r) => ({
        repo_id: r.id,
        full_name: r.full_name,
        name: r.name,
        provider: r.provider,
        default_branch: r.default_branch,
      }));
      const newRepos = selectedNewRepos.map((r) => ({
        id: r.id,
        external_id: r.id,
        full_name: r.full_name || r.name,
        name: r.name,
        owner: r.owner,
        provider: r.provider || "github",
        private: r.private,
        default_branch: r.default_branch || "main",
      }));
      await projectAnalysisAPI.upsertRepos(projectId, [...existingRepos, ...newRepos]);
      showToast("Repositories updated", "success");
      setAddRepoOpen(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update repos", "error");
    } finally {
      setSavingRepos(false);
    }
  }

  async function confirmRemoveRepo() {
    if (!repoToRemove) return;
    const repoId = repoToRemove.id;
    const remaining = (project?.repositories || [])
      .filter((r) => r.id !== repoId)
      .map((r) => ({
        repo_id: r.id,
        full_name: r.full_name,
        name: r.name,
        provider: r.provider,
        default_branch: r.default_branch,
      }));
    try {
      await projectAnalysisAPI.upsertRepos(projectId, remaining);
      showToast("Repository removed", "success");
      setRepoToRemove(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to remove repo", "error");
    }
  }

  async function saveBranch(repoId) {
    try {
      await projectAnalysisAPI.updateRepoBranch(projectId, repoId, editBranchValue.trim());
      showToast("Branch updated", "success");
      setEditingBranchId(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update branch", "error");
    }
  }

  // --- Documents ---

  // Build a Set of known SHA-256 hashes from already-uploaded project configs
  const knownConfigHashes = new Set(
    (configList || []).map((c) => c.content_hash).filter(Boolean)
  );

  // Async handler: classifies incoming files as duplicate / new before staging
  const handleDocFilesSelected = useCallback(
    async (incoming) => {
      const classified = await classifyFiles(incoming, knownConfigHashes);
      setUploadFiles((prev) => {
        const existing = new Set(prev.map((s) => s.file));
        const next = [...prev];
        for (const item of classified) {
          if (!existing.has(item.file)) next.push(item);
        }
        return next;
      });
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify([...knownConfigHashes])]
  );

  async function handleUploadConfigs() {
    if (uploadFiles.length === 0) return;

    const ts = Date.now();
    const queue = uploadFiles.map(({ file, isDuplicate }, i) => ({
      id: `${file.name}-${i}-${ts}`,
      file,
      status: isDuplicate ? "failed" : "pending",
      error: isDuplicate ? "Duplicate: identical content already uploaded" : null,
    }));

    const uploadable = queue.filter((q) => q.status === "pending");
    setUploadQueue(queue);
    setUploadTotal(uploadable.length);
    setUploadDone(0);
    setUploadFiles([]);
    setUploadResetKey((k) => k + 1);
    setUploading(true);

    let successCount = 0;

    await Promise.allSettled(
      uploadable.map(async ({ id, file }) => {
        setUploadQueue((q) =>
          q.map((item) => (item.id === id ? { ...item, status: "uploading" } : item))
        );
        try {
          await projectAnalysisAPI.uploadRuntimeConfig(projectId, file);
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
      showToast(`${successCount} file(s) uploaded`, "success");
      refetchConfigs();
    }
  }

  async function handleRetryDocUpload(item) {
    setUploadQueue((q) =>
      q.map((i) => (i.id === item.id ? { ...i, status: "uploading", error: null } : i))
    );
    try {
      await projectAnalysisAPI.uploadRuntimeConfig(projectId, item.file);
      setUploadDone((n) => n + 1);
      setUploadTotal((n) => n + 1);
      setUploadQueue((q) =>
        q.map((i) => (i.id === item.id ? { ...i, status: "done" } : i))
      );
      setTimeout(() => {
        setUploadQueue((q) => q.filter((i) => i.id !== item.id));
      }, 900);
      refetchConfigs();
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

  function dismissDocUploadFailed(id) {
    setUploadQueue((q) => q.filter((i) => i.id !== id));
  }

  async function handleDeleteConfig(configId) {
    try {
      await projectAnalysisAPI.deleteRuntimeConfig(projectId, configId);
      showToast("Document removed", "success");
      refetchConfigs();
    } catch (err) {
      showToast(err.message || "Failed to remove", "error");
    }
  }

  async function handleConfigStatus(configId, status) {
    try {
      await projectAnalysisAPI.updateConfigStatus(projectId, configId, status);
      showToast(`Marked as ${status}`, "success");
      refetchConfigs();
    } catch (err) {
      showToast(err.message || "Failed to update status", "error");
    }
  }

  // ---- Render ----

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse">
        {/* Back link */}
        <Skeleton className="h-4 w-28" />

        {/* Header card */}
        <div className="flex items-start justify-between rounded-md border border-border bg-surface p-6">
          <div className="flex items-start gap-4">
            <Skeleton className="h-12 w-12 shrink-0 rounded-md" />
            <div className="space-y-2">
              <Skeleton className="h-5 w-48" />
              <div className="flex items-center gap-2">
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-5 w-16 rounded-full" />
              </div>
              <Skeleton className="h-3 w-64" />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Skeleton className="h-8 w-28 rounded-md" />
            <Skeleton className="h-8 w-8 rounded-md" />
          </div>
        </div>

        {/* Tab strip */}
        <div className="flex gap-1 border-b border-border pb-0">
          {[80, 96, 88, 108, 100, 90, 60].map((w, i) => (
            <Skeleton key={i} className="h-8 rounded-t-md" style={{ width: w }} />
          ))}
        </div>

        {/* Content — overview tab layout */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="rounded-md border border-border bg-surface p-5 space-y-3">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-8 w-16" />
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-3 w-4/5" />
            </div>
          ))}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md border border-border bg-surface p-5 space-y-3">
            <Skeleton className="h-4 w-32" />
            {[1, 2, 3].map((i) => (
              <div key={i} className="flex items-center gap-3">
                <Skeleton className="h-6 w-6 rounded" />
                <Skeleton className="h-4 flex-1" />
                <Skeleton className="h-5 w-16 rounded-full" />
              </div>
            ))}
          </div>
          <div className="rounded-md border border-border bg-surface p-5 space-y-3">
            <Skeleton className="h-4 w-32" />
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="flex items-center justify-between">
                <Skeleton className="h-3 w-28" />
                <Skeleton className="h-3 w-16" />
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error || !project) {
    return (
      <EmptyState
        icon={FolderOpen}
        title="Project not found"
        message="This project may have been deleted."
        actionLabel="Back to Projects"
        onAction={() => nav("/projects")}
      />
    );
  }

  // Draft projects should resume their creation flow, not show the detail page
  if (project.status === "draft") {
    nav(`/projects/new?resume=${projectId}`, { replace: true });
    return null;
  }

  const projectRepos = project.repositories || [];
  const linkedRepoNames = new Set(projectRepos.map((r) => r.full_name || r.name));

  return (
    <div className="space-y-6">
      <button
        onClick={() => nav("/projects")}
        className="inline-flex items-center gap-1.5 text-sm text-text-2 hover:text-text"
      >
        <ArrowLeft size={16} /> Back to Projects
      </button>

      {/* ---- Header ---- */}
      <div className="flex items-start justify-between rounded-md border border-border bg-surface p-6">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-md bg-accent/10 text-accent-2">
            <FolderOpen size={24} />
          </div>
          <div className="min-w-0">
            {editingTitle ? (
              <div className="flex items-center gap-2">
                <input
                  autoFocus
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="rounded-sm border border-border bg-bg px-2 py-1 text-lg font-bold text-text outline-none focus:border-accent"
                />
                <button
                  onClick={saveTitle}
                  disabled={savingMeta || !editTitle.trim()}
                  className="rounded-sm p-1 text-emerald hover:bg-emerald/10"
                >
                  <Check size={16} />
                </button>
                <button
                  onClick={() => setEditingTitle(false)}
                  className="rounded-sm p-1 text-text-3 hover:bg-surface-2"
                >
                  <X size={16} />
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <h2 className="font-display text-lg font-bold text-text">
                  {project.display_name || project.name}
                </h2>
                {canWrite && (
                  <button
                    onClick={() => {
                      setEditTitle(project.name || "");
                      setEditingTitle(true);
                    }}
                    className="rounded-sm p-1 text-text-3 hover:text-accent-2"
                    title="Edit title"
                  >
                    <Pencil size={14} />
                  </button>
                )}
              </div>
            )}
            <div className="mt-1 flex items-center gap-2 text-xs text-text-3 flex-wrap">
              <span className="font-mono">{project.slug}</span>
              <span className="text-text-3/40">·</span>
              <Badge variant={project.status === "active" ? "connected" : "inactive"}>
                {project.status || "active"}
              </Badge>
              {project.environment && (() => {
                const envObj = (allEnvs || []).find((e) => e.value === project.environment);
                return envObj ? (
                  <>
                    <span className="text-text-3/40">·</span>
                    <EnvNeutralTag env={envObj} />
                  </>
                ) : null;
              })()}
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {canWrite && analysisStatus !== "running" && !anyPRRunning && (
            <Button variant="secondary" onClick={handleRun} loading={running}>
              <Rocket size={14} /> Run Analysis
            </Button>
          )}
          {canWrite && baseline?.finding_count > 0 && (
            <Button
              variant="primary"
              onClick={handleAutofix}
              loading={autofixRunning}
              disabled={autofixRunning || analysisStatus === "running"}
            >
              <Wrench size={14} /> Apply AutoFix
            </Button>
          )}
          {analysisStatus === "running" && (
            <div className="flex items-center gap-2 rounded-md border border-amber/30 bg-amber/10 px-3 py-1.5 text-xs font-medium text-amber">
              <span className="h-2 w-2 animate-pulse rounded-full bg-amber" />
              Analysis running…
            </div>
          )}
          {anyPRRunning && analysisStatus !== "running" && (
            <div className="flex items-center gap-2 rounded-md border border-amber/30 bg-amber/10 px-3 py-1.5 text-xs font-medium text-amber">
              <span className="h-2 w-2 animate-pulse rounded-full bg-amber" />
              PR Analysis running…
            </div>
          )}
          {hasPermission("projects:delete") && (
            <Button variant="danger" size="sm" onClick={() => setDeleteOpen(true)}>
              <Trash2 size={14} />
            </Button>
          )}
        </div>
      </div>

      <Tabs tabs={projectTabs} active={tab} onChange={setTab} />

      {tab === "readiness" && VITE_PRS_PROJECT_TAB_ENABLED && (
        <ReadinessTab projectId={projectId} orgId={orgId} />
      )}

      {/* ======== Overview ======== */}
      {tab === "overview" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md border border-border bg-surface p-5">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-text-3">
                Description
              </h3>
              {canWrite && !editingDesc && (
                <button
                  onClick={() => {
                    setEditDesc(project.description || "");
                    setEditingDesc(true);
                  }}
                  className="rounded-sm p-1 text-text-3 hover:text-accent-2"
                  title="Edit description"
                >
                  <Pencil size={12} />
                </button>
              )}
            </div>
            {editingDesc ? (
              <div className="space-y-2">
                <textarea
                  autoFocus
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  rows={4}
                  className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent"
                />
                <div className="flex justify-end gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setEditingDesc(false)}
                  >
                    Cancel
                  </Button>
                  <Button size="sm" onClick={saveDescription} loading={savingMeta}>
                    Save
                  </Button>
                </div>
              </div>
            ) : (
              <p className="text-sm text-text-2 whitespace-pre-wrap">
                {project.description || "No description set."}
              </p>
            )}
          </div>
          <div className="rounded-md border border-border bg-surface p-5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-text-3 mb-2">
              Details
            </h3>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-text-3">Created</dt>
                <dd className="text-text">
                  {project.created_at
                    ? new Date(project.created_at).toLocaleDateString()
                    : "—"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-3">Updated</dt>
                <dd className="text-text">
                  {project.updated_at
                    ? new Date(project.updated_at).toLocaleDateString()
                    : "—"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-3">Repos</dt>
                <dd className="text-text">
                  {project.repo_count ?? projectRepos.length ?? "—"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-3">Documents</dt>
                <dd className="text-text">{configList.length}</dd>
              </div>
              {/* Environment */}
              <div className="flex items-center justify-between pt-1 border-t border-border">
                <dt className="text-text-3">Environment</dt>
                <dd className="flex items-center gap-2">
                  {(() => {
                    const envObj = (allEnvs || []).find((e) => e.value === project.environment);
                    return envObj ? <EnvNeutralTag env={envObj} /> : <span className="text-xs text-text-3">—</span>;
                  })()}
                  {canWrite && (
                    <div className="relative group">
                      <button
                        className="rounded-sm p-0.5 text-text-3 hover:text-accent-2"
                        title="Change environment"
                        disabled={savingEnv}
                      >
                        <Pencil size={11} />
                      </button>
                      {/* Dropdown on hover */}
                      <div className="absolute right-0 top-full z-20 mt-1 hidden w-48 rounded-md border border-border bg-surface shadow-lg group-focus-within:block group-hover:block">
                        <EnvPickerDropdown
                          envs={allEnvs || []}
                          currentValue={project.environment}
                          saving={savingEnv || envsSaving}
                          onSelect={saveEnvironment}
                          onClear={() => saveEnvironment("")}
                          onAdd={addEnvironment}
                          onRemove={removeEnvironment}
                        />
                      </div>
                    </div>
                  )}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      )}

      {/* ======== Repositories ======== */}
      {tab === "repos" && (
        <div className="rounded-md border border-border bg-surface">
          <div className="flex items-center justify-between border-b border-border px-5 py-4">
            <div className="flex items-center gap-2">
              <GitBranch size={16} className="text-text-3" />
              <h3 className="text-sm font-semibold text-text">
                Linked Repositories ({projectRepos.length})
              </h3>
            </div>
            {canWrite && (
              <Button size="sm" variant="secondary" onClick={openAddRepos}>
                <Plus size={14} /> Add Repos
              </Button>
            )}
          </div>

          {/* VCS disconnected banner */}
          {projectRepos.length > 0 && livePRData?.vcs_connected === false && (
            <div className="flex items-start gap-3 border-b border-border bg-amber-500/10 px-5 py-3">
              <WifiOff size={15} className="mt-0.5 shrink-0 text-amber-500" />
              <div className="min-w-0">
                <p className="text-sm font-medium text-amber-600 dark:text-amber-400">
                  VCS integration is not connected
                </p>
                <p className="mt-0.5 text-xs text-text-2">
                  Repositories below are shown from the last sync. PR analysis and branch listing
                  require an active integration.{" "}
                  <a
                    href="/app/settings/integrations"
                    className="inline-flex items-center gap-0.5 text-accent underline underline-offset-2"
                  >
                    Connect from Settings <ExternalLink size={10} />
                  </a>
                </p>
              </div>
            </div>
          )}

          {projectRepos.length > 0 ? (
            <div className="divide-y divide-border">
              {groupReposByProviderOrg(projectRepos).map((group) => (
                <div key={`${group.provider}::${group.owner}`}>
                  {/* Group header */}
                  <div className="flex items-center gap-2 bg-surface-2/50 px-5 py-2">
                    <Building2 size={12} className="shrink-0 text-text-3" />
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-text-3">
                      {PROVIDER_LABELS[group.provider] || group.provider}
                    </span>
                    <span className="text-[11px] text-text-3">/</span>
                    <span className="text-[11px] font-semibold text-text-2">
                      {group.owner}
                    </span>
                    <span className="ml-auto rounded-full bg-surface px-2 py-0.5 text-[10px] text-text-3">
                      {group.repos.length} {group.repos.length === 1 ? "repo" : "repos"}
                    </span>
                  </div>
                  {/* Repos in this group */}
                  {group.repos.map((r) => (
                    <div
                      key={r.id}
                      className="flex items-center gap-4 px-5 py-3 hover:bg-surface-2/30 transition-colors"
                    >
                      <GitBranch size={14} className="shrink-0 text-text-3" />
                      <span className="flex-1 truncate font-mono text-xs text-text">
                        {r.name || r.full_name}
                      </span>
                      {livePRData?.vcs_connected === false && (
                        <Badge variant="warning" className="flex items-center gap-1">
                          <WifiOff size={9} /> Disconnected
                        </Badge>
                      )}
                      {/* Branch editor */}
                      {editingBranchId === r.id ? (
                        <div className="flex items-center gap-1">
                          <input
                            autoFocus
                            value={editBranchValue}
                            onChange={(e) => setEditBranchValue(e.target.value)}
                            className="w-28 rounded-sm border border-border bg-bg px-2 py-1 font-mono text-xs text-text outline-none focus:border-accent"
                          />
                          <button onClick={() => saveBranch(r.id)} className="rounded-sm p-0.5 text-emerald hover:bg-emerald/10">
                            <Check size={12} />
                          </button>
                          <button onClick={() => setEditingBranchId(null)} className="rounded-sm p-0.5 text-text-3 hover:bg-surface-2">
                            <X size={12} />
                          </button>
                        </div>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 font-mono text-xs text-text-2">
                          {r.default_branch || "main"}
                          {canWrite && (
                            <button
                              onClick={() => { setEditingBranchId(r.id); setEditBranchValue(r.default_branch || "main"); }}
                              className="rounded-sm p-0.5 text-text-3 hover:text-accent-2"
                              title="Change branch"
                            >
                              <Pencil size={10} />
                            </button>
                          )}
                        </span>
                      )}
                      {canWrite && (
                        <button
                          onClick={() => setRepoToRemove({ id: r.id, name: r.full_name || r.name })}
                          className="rounded-sm p-1.5 text-text-3 hover:text-rose"
                          title="Remove from project"
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ) : (
            <div className="py-12 text-center text-sm text-text-3">
              No repositories linked. Click "Add Repos" to link repositories.
            </div>
          )}
        </div>
      )}

      {/* ======== Documents ======== */}
      {tab === "documents" && (
        <div className="space-y-4">
          {canWrite && (
            <div className="rounded-md border border-border bg-surface p-6 space-y-4">
              {/* Type selector — top-left above the drop zone */}
              <div className="flex items-center gap-3">
                <label className="text-xs font-medium uppercase tracking-wider text-text-3">
                  Type
                </label>
                <div className="w-44">
                  <Select
                    value={docType}
                    onChange={(e) => setDocType(e.target.value)}
                    aria-label="Document type"
                  >
                    {DOC_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              <FileUpload
                accept=".md,.txt,.pdf,.json,.yaml,.yml,.toml,.xml,.doc,.docx"
                multiple
                maxSizeMB={25}
                label="Upload project documents"
                hint="Drag and drop files or folders — PRDs, requirements, architecture docs, configs"
                onFilesSelected={handleDocFilesSelected}
                resetKey={uploadResetKey}
                showFileList={false}
              />

              {/* Staged file list + upload button */}
              {uploadFiles.length > 0 && (
                <div className="space-y-2">
                  <ul className="space-y-1">
                    {uploadFiles.map(({ file: f, isDuplicate }, i) => (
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
                          onClick={() => setUploadFiles((prev) => prev.filter((_, idx) => idx !== i))}
                          className="text-text-3 hover:text-rose"
                        >
                          <X size={14} />
                        </button>
                      </li>
                    ))}
                  </ul>
                  {uploadFiles.some((s) => !s.isDuplicate) ? (
                    <div className="flex items-center justify-between">
                      {uploadFiles.some((s) => s.isDuplicate) && (
                        <p className="text-xs text-amber-500">
                          {uploadFiles.filter((s) => s.isDuplicate).length} duplicate{uploadFiles.filter((s) => s.isDuplicate).length > 1 ? "s" : ""} will be skipped
                        </p>
                      )}
                      <Button onClick={handleUploadConfigs} loading={uploading} size="sm" className="ml-auto">
                        <Upload size={14} /> Upload {uploadFiles.filter((s) => !s.isDuplicate).length} file{uploadFiles.filter((s) => !s.isDuplicate).length > 1 ? "s" : ""}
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
                  <ul className="space-y-1.5">
                    {uploadQueue.map((item) => (
                      <li
                        key={item.id}
                        className={`flex items-start gap-3 rounded-sm px-3 py-2 text-sm transition-opacity ${
                          item.status === "done" ? "opacity-40" : ""
                        }`}
                      >
                        <span className="mt-px shrink-0">
                          {item.status === "pending" && <Clock size={14} className="text-text-3" />}
                          {item.status === "uploading" && <Loader2 size={14} className="animate-spin text-accent-2" />}
                          {item.status === "done" && <CheckCircle2 size={14} className="text-emerald" />}
                          {item.status === "failed" && <XCircle size={14} className="text-rose" />}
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
                              onClick={() => handleRetryDocUpload(item)}
                              className="rounded p-1 text-text-3 hover:text-accent-2"
                            >
                              <RotateCcw size={13} />
                            </button>
                            <button
                              type="button"
                              title="Dismiss"
                              onClick={() => dismissDocUploadFailed(item.id)}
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

              <div className="border-t border-border pt-4">
                <button
                  onClick={() => setShowLinkForm(!showLinkForm)}
                  className="inline-flex items-center gap-2 text-xs font-medium text-accent-2 hover:text-accent"
                >
                  <LinkIcon size={12} />{" "}
                  {showLinkForm ? "Hide" : "Add external link (Figma, Notion, etc.)"}
                </button>
                {showLinkForm && (
                  <div className="mt-3 flex items-end gap-3">
                    <div className="flex-1">
                      <label className="mb-1 block text-xs text-text-3">Name</label>
                      <input
                        value={linkName}
                        onChange={(e) => setLinkName(e.target.value)}
                        placeholder="Figma mockups"
                        className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent"
                      />
                    </div>
                    <div className="flex-1">
                      <label className="mb-1 block text-xs text-text-3">URL</label>
                      <input
                        value={linkUrl}
                        onChange={(e) => setLinkUrl(e.target.value)}
                        placeholder="https://figma.com/file/..."
                        className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent"
                      />
                    </div>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={!linkUrl.trim() || !linkName.trim()}
                      onClick={() => {
                        showToast(
                          "External links require backend support — documented in BACKEND_GAPS.md",
                          "info",
                        );
                        setLinkUrl("");
                        setLinkName("");
                        setShowLinkForm(false);
                      }}
                    >
                      <Plus size={12} /> Add Link
                    </Button>
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="rounded-md border border-border bg-surface">
            <div className="flex items-center gap-2 border-b border-border px-5 py-4">
              <FileText size={16} className="text-text-3" />
              <h3 className="text-sm font-semibold text-text">Project Documents</h3>
            </div>
            {configsLoading ? (
              <div className="space-y-2 px-5 py-8">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-5/6" />
                <Skeleton className="h-4 w-4/6" />
              </div>
            ) : !Array.isArray(configList) || configList.length === 0 ? (
              <div className="py-8 text-center text-sm text-text-3">
                No documents uploaded yet. Upload PRDs, requirements, and configs above.
              </div>
            ) : (
              <DataTable
                columns={[
                  {
                    key: "filename",
                    label: "File",
                    render: (r) => (
                      <span className="font-mono text-xs">{r.filename || r.name}</span>
                    ),
                  },
                  {
                    key: "type",
                    label: "Type",
                    render: (r) => (
                      <Badge variant="default">{r.doc_type || "Config"}</Badge>
                    ),
                  },
                  {
                    key: "doc_status",
                    label: "Status",
                    render: (r) => {
                      const s = r.doc_status || "active";
                      if (s === "outdated")
                        return (
                          <Badge variant="warning">
                            <AlertTriangle size={10} className="mr-1" />
                            Outdated
                          </Badge>
                        );
                      if (s === "archived")
                        return (
                          <Badge variant="inactive">
                            <Archive size={10} className="mr-1" />
                            Archived
                          </Badge>
                        );
                      return <Badge variant="connected">Active</Badge>;
                    },
                  },
                  {
                    key: "size",
                    label: "Size",
                    render: (r) =>
                      r.size ? `${(r.size / 1024).toFixed(1)} KB` : "—",
                  },
                  ...(canWrite
                    ? [
                        {
                          key: "actions",
                          label: "",
                          render: (r) => {
                            const s = r.doc_status || "active";
                            return (
                              <div className="flex items-center gap-1">
                                {s === "active" && (
                                  <button
                                    onClick={() => handleConfigStatus(r.id, "outdated")}
                                    className="rounded-sm p-1.5 text-text-3 hover:text-amber"
                                    title="Mark as outdated"
                                  >
                                    <AlertTriangle size={14} />
                                  </button>
                                )}
                                {s !== "archived" && (
                                  <button
                                    onClick={() => handleConfigStatus(r.id, "archived")}
                                    className="rounded-sm p-1.5 text-text-3 hover:text-text-2"
                                    title="Archive"
                                  >
                                    <Archive size={14} />
                                  </button>
                                )}
                                {s !== "active" && (
                                  <button
                                    onClick={() => handleConfigStatus(r.id, "active")}
                                    className="rounded-sm p-1.5 text-text-3 hover:text-emerald"
                                    title="Restore to active"
                                  >
                                    <Check size={14} />
                                  </button>
                                )}
                                <button
                                  onClick={() => handleDeleteConfig(r.id)}
                                  className="rounded-sm p-1.5 text-text-3 hover:text-rose"
                                  title="Delete permanently"
                                >
                                  <Trash2 size={14} />
                                </button>
                              </div>
                            );
                          },
                        },
                      ]
                    : []),
                ]}
                data={configList}
              />
            )}
          </div>
        </div>
      )}

      {/* ======== Analysis Results ======== */}
      {tab === "results" && (
        <div className="space-y-6">
          {resultLoading ? (
            <div className="rounded-md border border-border bg-surface p-6 space-y-3">
              <Skeleton className="h-6 w-48" />
              <div className="grid grid-cols-4 gap-4">
                {[1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-20 w-full" />)}
              </div>
              <Skeleton className="h-40 w-full" />
            </div>
          ) : analysisStatus === "running" ? (
            <div className="rounded-md border border-border bg-surface p-8 text-center">
              <div className="mb-3 text-sm font-medium text-text">Analysis in progress…</div>
              <p className="text-xs text-text-3">Results will appear automatically when the analysis completes.</p>
            </div>
          ) : !baseline ? (
            <EmptyState
              icon={BarChart3}
              title="No analysis results yet"
              message="Run an analysis to generate a threat model and architecture diagram for this project."
              actionLabel={canWrite ? (anyPRRunning ? "Analysis in progress…" : "Run Analysis") : undefined}
              onAction={canWrite ? handleRun : undefined}
              actionDisabled={running || analysisStatus === "running" || anyPRRunning}
            />
          ) : (
            <>
              {/* Threat summary header */}
              <div className="rounded-md border border-border bg-surface p-6">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="text-sm font-semibold text-text">
                    Threat Assessment v{baseline.version}
                    {baseline.base_branch && (
                      <span className="ml-2 text-xs font-normal text-text-3">({baseline.base_branch})</span>
                    )}
                  </h3>
                  <span className="text-xs text-text-3">{baseline.finding_count ?? 0} findings total</span>
                </div>

                {/* Findings panel */}
                {(() => {
                  const allFindings = baseline.threat_model?.findings || [];
                  const getFindingType = (finding) => (finding.type || "").toUpperCase();
                  const getFindingCategory = (finding) => (
                    finding.type ||
                    finding.category ||
                    finding.categories?.[0] ||
                    ""
                  );
                  const getScaPackageLabel = (finding) => {
                    const pkg = finding.sca_details?.package;
                    if (!pkg?.name) return "";
                    const version = pkg.resolved_version || pkg.requested_specifier;
                    return `${pkg.ecosystem || ""} ${pkg.name}${version ? `@${version}` : ""}`.trim();
                  };

                  const SEV = [
                    { key: "critical", label: "Critical", border: "border-red-500/40",    text: "text-red-400",    bg: "bg-red-500/10",    bar: "bg-red-500",    badge: "bg-red-500/15 text-red-400 border border-red-500/30" },
                    { key: "high",     label: "High",     border: "border-orange-500/40", text: "text-orange-400", bg: "bg-orange-500/10", bar: "bg-orange-500", badge: "bg-orange-500/15 text-orange-400 border border-orange-500/30" },
                    { key: "medium",   label: "Medium",   border: "border-yellow-500/40", text: "text-yellow-400", bg: "bg-yellow-500/10", bar: "bg-yellow-500", badge: "bg-yellow-500/15 text-yellow-400 border border-yellow-500/30" },
                    { key: "low",      label: "Low",      border: "border-blue-500/40",   text: "text-blue-400",   bg: "bg-blue-500/10",   bar: "bg-blue-500",   badge: "bg-blue-500/15 text-blue-400 border border-blue-500/30" },
                  ];

                  const matchesSearch = (f) => {
                    if (!threatSearch) return true;
                    const q = threatSearch.toLowerCase();
                    const category = getFindingCategory(f).toLowerCase();
                    const type = getFindingType(f).toLowerCase();
                    const scaPackage = getScaPackageLabel(f).toLowerCase();
                    const scaReasons = (f.sca_details?.reason_codes || []).join(" ").toLowerCase();
                    return (
                      (f.title || "").toLowerCase().includes(q) ||
                      (f.threat_description || "").toLowerCase().includes(q) ||
                      (f.description || "").toLowerCase().includes(q) ||
                      category.includes(q) ||
                      type.includes(q) ||
                      scaPackage.includes(q) ||
                      scaReasons.includes(q) ||
                      (f.fix || "").toLowerCase().includes(q)
                    );
                  };

                  const totalVisible = allFindings.filter(matchesSearch).length;

                  return (
                    <>
                      {/* Summary cards */}
                      <div className="grid grid-cols-4 gap-3 mb-4">
                        {SEV.map(({ key, label, border, text, bg }) => {
                          const total = allFindings.filter((f) => (f.severity || "").toLowerCase() === key).length;
                          const matched = threatSearch
                            ? allFindings.filter((f) => (f.severity || "").toLowerCase() === key && matchesSearch(f)).length
                            : null;
                          return (
                            <button
                              key={key}
                              onClick={() => toggleSeverityGroup(key)}
                              title={collapsedSeverities.has(key) ? "Click to expand" : "Click to collapse"}
                              className={`rounded-md border p-3 text-center transition-all ${border} ${text} ${bg} hover:opacity-80 ${collapsedSeverities.has(key) ? "opacity-50" : ""}`}
                            >
                              <div className="text-2xl font-bold">
                                {matched !== null ? matched : total}
                              </div>
                              <div className="text-xs uppercase opacity-80 mt-0.5">{label}</div>
                              {matched !== null && matched !== total && (
                                <div className="text-[10px] mt-0.5 opacity-50">of {total}</div>
                              )}
                            </button>
                          );
                        })}
                      </div>

                      {/* Search bar */}
                      {allFindings.length > 0 && (
                        <div className="mb-4 flex items-center gap-3 rounded-md border border-border bg-bg px-3 py-2">
                          <Search size={14} className="shrink-0 text-text-3" />
                          <input
                            type="text"
                            value={threatSearch}
                            onChange={(e) => setThreatSearch(e.target.value)}
                            placeholder="Search findings by title, description, category, package…"
                            className="flex-1 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
                          />
                          {threatSearch && (
                            <span className="shrink-0 text-xs text-text-3">{totalVisible} result{totalVisible !== 1 ? "s" : ""}</span>
                          )}
                          {threatSearch && (
                            <button
                              onClick={() => setThreatSearch("")}
                              className="shrink-0 text-xs text-text-3 hover:text-text ml-1"
                            >
                              <X size={13} />
                            </button>
                          )}
                        </div>
                      )}

                      {/* Grouped findings */}
                      {allFindings.length === 0 ? (
                        <p className="text-sm text-text-3 text-center py-4">No findings recorded.</p>
                      ) : totalVisible === 0 ? (
                        <p className="text-sm text-text-3 text-center py-6">No findings match "{threatSearch}".</p>
                      ) : (
                        <div className="space-y-4">
                          {SEV.map(({ key, label, text, bar, badge }) => {
                            const groupItems = allFindings
                              .map((f, globalIdx) => ({ finding: f, globalIdx }))
                              .filter(({ finding }) =>
                                (finding.severity || "").toLowerCase() === key && matchesSearch(finding),
                              );

                            if (groupItems.length === 0) return null;
                            const isCollapsed = collapsedSeverities.has(key);

                            return (
                              <div key={key}>
                                {/* Severity group header */}
                                <button
                                  onClick={() => toggleSeverityGroup(key)}
                                  className="mb-1.5 flex w-full items-center gap-2 rounded-sm px-1 py-1 hover:bg-surface-2/50 transition-colors"
                                >
                                  <span className={`h-3 w-1 rounded-full ${bar}`} />
                                  <span className={`text-xs font-semibold uppercase tracking-wider ${text}`}>
                                    {label}
                                  </span>
                                  <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${badge}`}>
                                    {groupItems.length}
                                  </span>
                                  <span className="ml-auto text-text-3">
                                    {isCollapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
                                  </span>
                                </button>

                                {/* Findings rows */}
                                {!isCollapsed && (
                                  <div className="space-y-1 pl-3">
                                    {groupItems.map(({ finding, globalIdx }) => {
                                      const isExpanded = expandedFindings.has(globalIdx);
                                      const findingCategory = getFindingCategory(finding);
                                      const findingType = getFindingType(finding);
                                      const isScaFinding = findingType === "SCA";
                                      const scaDetails = finding.sca_details || null;
                                      const hasDetails =
                                        finding.threat_description ||
                                        finding.description ||
                                        finding.locations?.length > 0 ||
                                        finding.file_path ||
                                        finding.fix ||
                                        finding.remediation ||
                                        finding.recommended_fix ||
                                        finding.impact ||
                                        finding.likelihood ||
                                        findingCategory ||
                                        finding.cwe ||
                                        finding.cvss ||
                                        finding.references?.length > 0 ||
                                        scaDetails;

                                      return (
                                        <div key={globalIdx} className="rounded-md border border-border bg-bg overflow-hidden">
                                          <button
                                            onClick={() => hasDetails && toggleFinding(globalIdx)}
                                            className={`flex w-full items-start gap-3 px-4 py-3 text-left ${hasDetails ? "hover:bg-surface/50" : ""} transition-colors`}
                                          >
                                            <div className="min-w-0 flex-1">
                                              <span className="text-sm font-medium text-text leading-snug">
                                                {finding.title}
                                              </span>
                                              {!isExpanded && finding.threat_description && (
                                                <p className="mt-0.5 text-xs text-text-3 line-clamp-1">
                                                  {finding.threat_description}
                                                </p>
                                              )}
                                            </div>
                                            <div className="flex shrink-0 items-center gap-2">
                                              {findingType && (
                                                <span className={`hidden sm:inline rounded px-1.5 py-0.5 text-[10px] uppercase tracking-wide ${
                                                  isScaFinding
                                                    ? "bg-violet-500/15 text-violet-300 border border-violet-500/30"
                                                    : "bg-surface-2 text-text-3"
                                                }`}>
                                                  {findingType}
                                                </span>
                                              )}
                                              {!isScaFinding && findingCategory && (
                                                <span className="hidden sm:inline rounded px-1.5 py-0.5 text-[10px] bg-surface-2 text-text-3 uppercase tracking-wide">
                                                  {findingCategory}
                                                </span>
                                              )}
                                              {hasDetails && (
                                                isExpanded
                                                  ? <ChevronUp size={13} className="text-text-3" />
                                                  : <ChevronDown size={13} className="text-text-3" />
                                              )}
                                            </div>
                                          </button>

                                          {isExpanded && (
                                            <div className="border-t border-border/50 px-4 pb-4 space-y-3">
                                              {(finding.threat_description || finding.description) && (
                                                <div className="pt-3">
                                                  <div className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-text-3">
                                                    <BookOpen size={11} /> Description
                                                  </div>
                                                  <p className="text-sm text-text-2 leading-relaxed">
                                                    {finding.threat_description || finding.description}
                                                  </p>
                                                  {finding.threat_description && finding.description && finding.description !== finding.threat_description && (
                                                    <p className="mt-1.5 text-xs text-text-3 leading-relaxed">{finding.description}</p>
                                                  )}
                                                </div>
                                              )}

                                              {(finding.impact || finding.likelihood || finding.cvss || finding.cwe) && (
                                                <div className="flex flex-wrap gap-4">
                                                  {finding.impact && (
                                                    <div>
                                                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Impact</div>
                                                      <span className="text-xs text-text-2 capitalize">{finding.impact}</span>
                                                    </div>
                                                  )}
                                                  {finding.likelihood && (
                                                    <div>
                                                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Likelihood</div>
                                                      <span className="text-xs text-text-2 capitalize">{finding.likelihood}</span>
                                                    </div>
                                                  )}
                                                  {finding.cvss && (
                                                    <div>
                                                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">CVSS</div>
                                                      <span className="text-xs font-mono text-text-2">{finding.cvss}</span>
                                                    </div>
                                                  )}
                                                  {finding.cwe && (
                                                    <div>
                                                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">CWE</div>
                                                      <span className="text-xs font-mono text-text-2">{finding.cwe}</span>
                                                    </div>
                                                  )}
                                                </div>
                                              )}

                                              {scaDetails && (
                                                <>
                                                  <div className="grid gap-3 md:grid-cols-2">
                                                    {scaDetails.package && (
                                                      <div className="rounded-md border border-border/60 bg-surface-2/40 px-3 py-2.5">
                                                        <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Dependency</div>
                                                        <div className="text-xs text-text-2">
                                                          <span className="font-mono">{scaDetails.package.ecosystem}:{scaDetails.package.name}</span>
                                                          {(scaDetails.package.resolved_version || scaDetails.package.requested_specifier) && (
                                                            <span className="text-text-3">
                                                              {" "}@
                                                              {scaDetails.package.resolved_version || scaDetails.package.requested_specifier}
                                                            </span>
                                                          )}
                                                        </div>
                                                        {scaDetails.relationship && (
                                                          <div className="mt-1 text-[11px] text-text-3 capitalize">
                                                            {String(scaDetails.relationship).replaceAll("_", " ")}
                                                          </div>
                                                        )}
                                                      </div>
                                                    )}

                                                    {(scaDetails.exploitability || scaDetails.static_reachability || scaDetails.semantic_reachability) && (
                                                      <div className="rounded-md border border-border/60 bg-surface-2/40 px-3 py-2.5">
                                                        <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Reachability & Exploitability</div>
                                                        <div className="space-y-1 text-xs text-text-2">
                                                          {scaDetails.exploitability?.level && (
                                                            <div>
                                                              Exploitability: <span className="capitalize">{String(scaDetails.exploitability.level).replaceAll("_", " ")}</span>
                                                            </div>
                                                          )}
                                                          {scaDetails.static_reachability?.label && (
                                                            <div>
                                                              Static reachability: <span className="capitalize">{String(scaDetails.static_reachability.label).replaceAll("_", " ")}</span>
                                                            </div>
                                                          )}
                                                          {scaDetails.semantic_reachability?.label && (
                                                            <div>
                                                              Semantic reachability: <span className="capitalize">{String(scaDetails.semantic_reachability.label).replaceAll("_", " ")}</span>
                                                            </div>
                                                          )}
                                                        </div>
                                                      </div>
                                                    )}
                                                  </div>

                                                  {scaDetails.dependency_paths?.length > 0 && (
                                                    <div>
                                                      <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-text-3">Dependency Paths</div>
                                                      <div className="space-y-1">
                                                        {scaDetails.dependency_paths.map((path, pathIdx) => {
                                                          const pathLabel = (path.nodes || [])
                                                            .map((node) => node.name)
                                                            .filter(Boolean)
                                                            .join(" -> ");
                                                          return (
                                                            <div key={pathIdx} className="rounded bg-surface-2/50 px-2 py-1 font-mono text-xs text-text-2 break-all">
                                                              {pathLabel || "Path unavailable"}
                                                              {path.truncated && <span className="text-text-3"> (truncated)</span>}
                                                            </div>
                                                          );
                                                        })}
                                                      </div>
                                                    </div>
                                                  )}
                                                </>
                                              )}

                                              {(finding.locations?.length > 0 || finding.file_path) && (
                                                <div>
                                                  <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-text-3">
                                                    <MapPin size={11} /> Locations
                                                  </div>
                                                  <div className="space-y-1">
                                                    {(finding.locations?.length > 0
                                                      ? finding.locations
                                                      : [{ file: finding.file_path, lines: finding.line != null ? `${finding.line}-${finding.line}` : undefined }]
                                                    ).map((loc, li) => (
                                                      <div key={li} className="flex items-center gap-2 rounded bg-surface-2/50 px-2 py-1">
                                                        <span className="font-mono text-xs text-text-2">{loc.file}</span>
                                                        {loc.lines && <span className="text-xs text-text-3">:{typeof loc.lines === 'object' ? `${loc.lines.start}-${loc.lines.end}` : loc.lines}</span>}
                                                        {loc.description && <span className="text-xs text-text-3">— {loc.description}</span>}
                                                      </div>
                                                    ))}
                                                  </div>
                                                </div>
                                              )}

                                              {(finding.fix || finding.remediation || finding.recommended_fix) && (
                                                <div className="rounded-md border border-emerald/20 bg-emerald/5 px-3 py-2.5">
                                                  <div className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-emerald/80">
                                                    <Wrench size={11} /> Recommended Fix
                                                  </div>
                                                  <p className="text-xs text-text-2 leading-relaxed">{finding.fix || finding.remediation || finding.recommended_fix}</p>
                                                </div>
                                              )}

                                              {finding.references?.length > 0 && (
                                                <div>
                                                  <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-text-3">
                                                    <Zap size={11} /> References
                                                  </div>
                                                  <div className="space-y-0.5">
                                                    {finding.references.map((ref, ri) =>
                                                      typeof ref === "string" ? (
                                                        <a key={ri} href={ref} target="_blank" rel="noopener noreferrer" className="block text-xs text-accent-2 hover:underline truncate">{ref}</a>
                                                      ) : (
                                                        <a key={ri} href={ref.url} target="_blank" rel="noopener noreferrer" className="block text-xs text-accent-2 hover:underline">{ref.title || ref.url}</a>
                                                      ),
                                                    )}
                                                  </div>
                                                </div>
                                              )}
                                            </div>
                                          )}
                                        </div>
                                      );
                                    })}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>

              {baseline.architecture_mermaid && (
                <div className="rounded-md border border-border bg-surface px-5 py-3">
                  <p className="text-xs text-text-3 flex items-center gap-1.5">
                    <Network size={12} className="text-accent-2" />
                    Architecture diagram available — view it in the{" "}
                    <button
                      onClick={() => setTab("architecture")}
                      className="text-accent-2 underline underline-offset-2 hover:text-accent"
                    >
                      Architecture tab
                    </button>
                  </p>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* ======== Architecture ======== */}
      {tab === "architecture" && (
        <div className="space-y-4">
          {resultLoading ? (
            <div className="rounded-md border border-border bg-surface p-6 space-y-3">
              <div className="flex items-center gap-2">
                <Network size={16} className="text-text-3" />
                <div className="h-4 w-40 rounded bg-surface-2 animate-pulse" />
              </div>
              <div className="h-72 w-full rounded bg-surface-2 animate-pulse" />
            </div>
          ) : !baseline ? (
            <div className="rounded-md border border-border bg-surface">
              <div className="flex flex-col items-center justify-center py-16 px-8 text-center">
                <Network size={36} className="mb-4 text-text-3 opacity-40" />
                <p className="text-sm font-medium text-text mb-1">No architecture diagram yet</p>
                <p className="text-xs text-text-3 mb-5">
                  Run an analysis to automatically generate an architecture diagram for this project.
                </p>
                {canWrite && (
                  <button
                    onClick={handleRun}
                    disabled={running || analysisStatus === "running" || anyPRRunning}
                    className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-xs font-medium text-white hover:bg-accent/90 transition-colors disabled:opacity-50 disabled:pointer-events-none"
                  >
                    {(running || analysisStatus === "running" || anyPRRunning) ? (
                      <><Loader2 size={13} className="animate-spin" /> Analysis in progress…</>
                    ) : (
                      <><Rocket size={13} /> Run Analysis</>
                    )}
                  </button>
                )}
              </div>
            </div>
          ) : !baseline.architecture_mermaid ? (
            <div className="rounded-md border border-border bg-surface flex flex-col items-center justify-center py-16 px-8 text-center">
              <Network size={32} className="mb-3 text-text-3 opacity-40" />
              <p className="text-sm font-medium text-text mb-1">No diagram in this baseline</p>
              <p className="text-xs text-text-3">Re-run the analysis to generate an architecture diagram.</p>
            </div>
          ) : (
            <>
              {/* ── Toolbar ── */}
              {/* ── Slim action bar ── */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-surface px-3 py-2">
                <div className="flex items-center gap-2">
                  {wasNormalized && (
                    <span
                      title="The AI-generated diagram had syntax issues that were automatically fixed for rendering. View source to compare."
                      className="flex items-center gap-1 rounded-full border border-yellow-500/30 bg-yellow-500/10 px-2.5 py-0.5 text-[11px] font-medium text-yellow-400 cursor-help"
                    >
                      ✦ Auto-fixed
                    </span>
                  )}
                  <span className="text-[11px] text-text-3">
                    Scroll to zoom · drag to pan · double-click to zoom in · [Fit] resets view
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => setShowDiagramSource((v) => !v)}
                    className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                      showDiagramSource ? "bg-surface-2 text-text" : "text-text-3 hover:bg-surface-2 hover:text-text"
                    }`}
                  >
                    {showDiagramSource ? "Hide source" : "View source"}
                  </button>
                  <button
                    onClick={copyDiagramSource}
                    title="Copy diagram source"
                    className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-text-3 hover:bg-surface-2 hover:text-text transition-colors"
                  >
                    {diagramCopied
                      ? <><CheckIcon size={13} className="text-emerald-400" /> Copied!</>
                      : <><Copy size={13} /> Copy</>}
                  </button>
                  <a
                    href="https://mermaid.live"
                    target="_blank"
                    rel="noopener noreferrer"
                    title="Open mermaid.live — paste the Fixed source to edit and share"
                    className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-accent-2 hover:bg-accent/10 hover:text-accent transition-colors border border-accent/20"
                  >
                    <Maximize2 size={12} /> mermaid.live
                  </a>
                </div>
              </div>

              {/* ── Diagram canvas (self-contained pan+zoom+fullscreen) ── */}
              <MermaidDiagram
                chart={normalizedChart}
                rawSource={baseline.architecture_mermaid}
              />

              {/* ── Source panel (collapsible) ── */}
              {showDiagramSource && (
                <div className="rounded-md border border-border bg-surface overflow-hidden">
                  {/* Panel header with tabs when normalization changed the source */}
                  <div className="flex items-center justify-between border-b border-border px-4 py-2">
                    <div className="flex items-center gap-0.5">
                      {wasNormalized ? (
                        <>
                          <button
                            onClick={() => setDiagramSourceView("normalized")}
                            className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                              diagramSourceView === "normalized"
                                ? "bg-surface-2 text-text"
                                : "text-text-3 hover:text-text"
                            }`}
                          >
                            Fixed
                          </button>
                          <button
                            onClick={() => setDiagramSourceView("original")}
                            className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                              diagramSourceView === "original"
                                ? "bg-surface-2 text-text"
                                : "text-text-3 hover:text-text"
                            }`}
                          >
                            Original (AI output)
                          </button>
                        </>
                      ) : (
                        <span className="text-xs font-medium text-text-3 uppercase tracking-wider">Mermaid source</span>
                      )}
                    </div>
                    <button
                      onClick={copyDiagramSource}
                      className="flex items-center gap-1 text-xs text-text-3 hover:text-text transition-colors"
                    >
                      {diagramCopied ? <CheckIcon size={11} className="text-emerald-400" /> : <Copy size={11} />}
                      {diagramCopied ? "Copied" : "Copy"}
                    </button>
                  </div>

                  {/* If normalised, show a brief diff summary */}
                  {wasNormalized && diagramSourceView === "normalized" && (
                    <div className="border-b border-border/50 bg-yellow-500/5 px-4 py-2 text-[11px] text-yellow-400/80 flex items-center gap-1.5">
                      ✦ This is the auto-fixed version sent to the renderer. Switch to "Original" to see the raw AI output.
                    </div>
                  )}
                  {wasNormalized && diagramSourceView === "original" && (
                    <div className="border-b border-border/50 bg-surface-2/50 px-4 py-2 text-[11px] text-text-3 flex items-center gap-1.5">
                      Raw output from the AI agent — not rendered directly. Switch to "Fixed" to see what is rendered.
                    </div>
                  )}

                  <pre className="overflow-x-auto p-4 font-mono text-xs text-text-2 leading-relaxed whitespace-pre">
                    {diagramSourceView === "original"
                      ? baseline.architecture_mermaid
                      : normalizedChart}
                  </pre>
                </div>
              )}

              {/* ── Baseline metadata ── */}
              <div className="flex items-center gap-3 text-xs text-text-3">
                <Network size={11} />
                <span>
                  Baseline v{baseline.version}
                  {baseline.base_branch && <> · <span className="font-mono">{baseline.base_branch}</span></>}
                  {baseline.created_at && (
                    <> · Generated {new Date(baseline.created_at).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })}</>
                  )}
                </span>
              </div>
            </>
          )}
        </div>
      )}

      {/* ======== PR Analytics ======== */}
      {tab === "pr-analytics" && (() => {
        /* ── Helpers scoped to pr-analytics tab ───────────────────── */
        const MONTHS_SHORT = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
        function fmtShortDate(iso) {
          if (!iso) return "—";
          const d = new Date(iso);
          if (isNaN(d)) return iso.split("T")[0];
          return `${MONTHS_SHORT[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`;
        }

        const ACTION_CONFIG = {
          approve:  { label: "Approve",  Icon: CheckCircle2,   bg: "bg-emerald/10", border: "border-emerald/30", text: "text-emerald" },
          approved: { label: "Approved", Icon: CheckCircle2,   bg: "bg-emerald/10", border: "border-emerald/30", text: "text-emerald" },
          review:   { label: "Review",   Icon: ScanSearch,     bg: "bg-amber/10",   border: "border-amber/30",   text: "text-amber"   },
          escalate: { label: "Escalate", Icon: AlertTriangle,  bg: "bg-rose/10",    border: "border-rose/30",    text: "text-rose"    },
          block:    { label: "Block",    Icon: XCircle,        bg: "bg-rose/10",    border: "border-rose/30",    text: "text-rose"    },
          blocked:  { label: "Blocked",  Icon: XCircle,        bg: "bg-rose/10",    border: "border-rose/30",    text: "text-rose"    },
        };

        function RecommendationBadge({ action }) {
          if (!action) return <span className="text-text-3">—</span>;
          const key = action.toLowerCase();
          const cfg = ACTION_CONFIG[key] || {
            label: action.charAt(0).toUpperCase() + action.slice(1),
            Icon: null,
            bg: "bg-surface-2", border: "border-border", text: "text-text-3",
          };
          const { label, Icon, bg, border, text } = cfg;
          return (
            <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium ${bg} ${border} ${text}`}>
              {Icon && <Icon size={11} />}
              {label}
            </span>
          );
        }

        function FindingCount({ value, type = "new" }) {
          const n = value ?? null;
          if (n === null) return <span className="text-text-3">—</span>;
          const colorClass = n === 0
            ? "text-text-3"
            : type === "new"
            ? "font-semibold text-rose"
            : type === "modified"
            ? "font-semibold text-amber"
            : "font-semibold text-emerald";
          return <span className={`tabular-nums text-xs ${colorClass}`}>{n}</span>;
        }

        function PRFindingCard({ finding }) {
          const [open, setOpen] = React.useState(false);
          const title = finding.title || finding.name || "Untitled Finding";
          const sev = (finding.severity || "").toLowerCase();
          const sevColor =
            sev === "critical" ? "bg-rose/10 text-rose border-rose/30" :
            sev === "high"     ? "bg-orange-500/10 text-orange-400 border-orange-500/30" :
            sev === "medium"   ? "bg-amber-500/10 text-amber-400 border-amber-500/30" :
            sev === "low"      ? "bg-blue-500/10 text-blue-400 border-blue-500/30" :
                                 "bg-surface-3 text-text-3 border-border";
          const locations = finding.locations || [];
          const fix = finding.fix || finding.remediation || finding.recommendation || "";
          const description = finding.threat_description || finding.description || "";
          return (
            <div className="rounded-md border border-border bg-surface overflow-hidden">
              <button
                type="button"
                className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-surface-2/50 transition-colors"
                onClick={() => setOpen((v) => !v)}
              >
                <span className={`mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${sevColor}`}>
                  {sev || "?"}
                </span>
                <span className="flex-1 text-sm font-medium text-text">{title}</span>
                <span className="shrink-0 text-[10px] text-text-3 transition-transform duration-150" style={{ transform: open ? "rotate(90deg)" : "none" }}>▶</span>
              </button>
              {open && (
                <div className="border-t border-border/50 px-4 pb-4 pt-3 space-y-3">
                  {description && (
                    <div>
                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Description</div>
                      <p className="text-xs text-text-2 leading-relaxed">{description}</p>
                    </div>
                  )}
                  {locations.length > 0 && (
                    <div>
                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Location</div>
                      <div className="space-y-1">
                        {locations.map((loc, li) => (
                          <div key={li} className="flex items-center gap-2 rounded bg-surface-2/50 px-2 py-1">
                            <span className="font-mono text-xs text-text-2">{loc.file || loc.path || loc}</span>
                            {loc.line && <span className="font-mono text-[10px] text-text-3">:{loc.line}</span>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  {fix && (
                    <div>
                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-text-3">Remediation</div>
                      <p className="text-xs text-text-2 leading-relaxed">{fix}</p>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        }

        return (
        <div className="space-y-6">
          {/* Summary cards */}
          {prSummaryLoading ? (
            <div className="grid grid-cols-3 gap-4">
              {[1, 2, 3].map((i) => <div key={i} className="rounded-md border border-border bg-surface p-5"><Skeleton className="h-8 w-16 mb-2" /><Skeleton className="h-3 w-24" /></div>)}
            </div>
          ) : prSummaryData ? (
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div className="rounded-md border border-border bg-surface p-5">
                <div className="text-2xl font-bold text-text">{prSummaryData.total_prs_analyzed ?? 0}</div>
                <div className="mt-1 text-xs text-text-3">PRs Analyzed</div>
              </div>
              {["approve", "review", "escalate"].map((action) => (
                <div key={action} className="rounded-md border border-border bg-surface p-5">
                  <div className="text-2xl font-bold text-text">{prSummaryData.by_action?.[action] ?? 0}</div>
                  <div className="mt-1 text-xs capitalize text-text-3">{action}</div>
                </div>
              ))}
            </div>
          ) : null}

          {/* Latest baseline posture */}
          {prSummaryData?.latest_baseline && (
            <div className="rounded-md border border-border bg-surface p-5">
              <h4 className="text-xs font-medium uppercase tracking-wider text-text-3 mb-3">Current Risk Posture</h4>
              <div className="flex items-center gap-6">
                <div>
                  <div className="text-2xl font-bold text-text">{prSummaryData.latest_baseline.finding_count ?? 0}</div>
                  <div className="text-xs text-text-3">Active Findings</div>
                </div>
                <div>
                  <div className="text-sm font-medium text-text">Baseline v{prSummaryData.latest_baseline.version ?? "—"}</div>
                  <div className="text-xs text-text-3">{prSummaryData.latest_baseline.created_at?.split("T")[0] ?? ""}</div>
                </div>
              </div>
            </div>
          )}

          {/* PR table — live from VCS plugin (provider-agnostic) */}
          <div className="rounded-md border border-border bg-surface">
            <div className="flex items-center justify-between border-b border-border px-5 py-4">
              <div>
                <h4 className="text-sm font-semibold text-text">Pull Requests</h4>
                <p className="text-xs text-text-3 mt-0.5">
                  {livePRsConfigured
                    ? "Live from your connected VCS — trigger analysis from any open PR."
                    : "Connect a VCS integration in Settings to list PRs directly from your provider."}
                </p>
              </div>
              <div className="flex items-center gap-3">
                {(livePRData?.any_in_progress || prRuns.some((r) => ACTIVE_PR_STATUSES.has(r.status))) && (
                  <div className="flex items-center gap-2 text-xs text-amber-400">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-400" />
                    Analysis in progress
                  </div>
                )}
                {livePRsConfigured && (
                  <button
                    onClick={refetchLivePRs}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-text-3 hover:text-text hover:bg-surface-2 transition-colors"
                    title="Refresh from VCS"
                  >
                    <RotateCcw size={12} />
                    Refresh
                  </button>
                )}
              </div>
            </div>

            {livePRLoading || prRunsLoading ? (
              <div className="divide-y divide-border/50">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="flex gap-4 px-5 py-3 items-center">
                    <Skeleton className="h-3 w-12" />
                    <Skeleton className="h-3 w-48" />
                    <Skeleton className="h-5 w-20 rounded-full" />
                    <Skeleton className="h-5 w-16 rounded-full ml-auto" />
                  </div>
                ))}
              </div>
            ) : livePRsConfigured && livePRs !== null ? (
              /* ── Live VCS view ── */
              livePRs.length === 0 ? (
                <div className="py-12 text-center text-sm text-text-3">
                  No open pull requests found in linked repositories.
                </div>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs uppercase tracking-wider text-text-3">
                      <th className="px-5 py-3 text-left">PR</th>
                      <th className="px-5 py-3 text-left">Title / Repo</th>
                      <th className="px-5 py-3 text-left">Analysis Status</th>
                      <th className="px-5 py-3 text-left">Commit</th>
                      <th className="px-5 py-3 text-left">Updated</th>
                      {canWrite && <th className="px-5 py-3 text-right">Action</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {livePRs.map((pr) => {
                      const prNumber = pr.number;
                      const run = pr.analysis_run;
                      const key = prKey(pr);
                      const status = optimisticPRStatuses[key] ?? pr.analysis_status;
                      const analysisQuality = pr.analysis_quality ?? run?.analysis_quality;
                      const artifactPresent = pr.artifact_present ?? run?.artifact_present;
                      const needsReview = prNeedsReview(status, analysisQuality, artifactPresent);
                      const isActive = ACTIVE_PR_STATUSES.has(status);
                      const isTriggering = triggeringPR === key;
                      const commitMismatch = run?.head_sha && run?.latest_head_sha && run.head_sha !== run.latest_head_sha;
                      const isTerminalAnalyzed = TERMINAL_ANALYZED_STATUSES.has(status);
                      const showViewResults = canWrite && status === PR_STATUS.COMPLETED && artifactPresent === true && !needsReview;
                      const showReanalyze = canWrite && !isActive && (status === PR_STATUS.OUTDATED || commitMismatch) && pr.can_trigger && !optimisticPRStatuses[key];
                      const showRunAnalysis = canWrite && !isActive && !isTerminalAnalyzed && (status === PR_STATUS.NOT_RUN || status === PR_STATUS.FAILED) && pr.can_trigger && !optimisticPRStatuses[key];
                      const showFailedOnly = status === PR_STATUS.COMPLETED && artifactPresent === false;

                      return (
                        <tr
                          key={`${pr.repo_full_name}/${prNumber}`}
                          className={`hover:bg-surface-2/30 transition-colors ${isActive ? "bg-amber-500/5" : ""}`}
                        >
                          <td className="px-5 py-3 font-mono text-xs">
                            <a
                              href={pr.html_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-accent-2 hover:underline"
                            >
                              #{prNumber}
                            </a>
                            {pr.draft && (
                              <span className="ml-1.5 rounded bg-surface-2 px-1 py-0.5 text-[9px] text-text-3">Draft</span>
                            )}
                          </td>
                          <td className="px-5 py-3 max-w-[240px]">
                            <div className="text-text truncate text-xs font-medium">{pr.title || "—"}</div>
                            <div className="text-text-3 truncate text-[10px] font-mono">{pr.repo_full_name}</div>
                            {pr.author && (
                              <div className="text-text-3 text-[10px]">by {pr.author}</div>
                            )}
                          </td>
                          <td className="px-5 py-3">
                            <div className="flex flex-col gap-1">
                              <PRStatusBadge
                                status={status}
                                analysisQuality={analysisQuality}
                                artifactPresent={artifactPresent}
                              />
                              {commitMismatch && status !== PR_STATUS.OUTDATED && (
                                <span className="text-[10px] text-orange-400">New commits detected</span>
                              )}
                              {status === PR_STATUS.OUTDATED && (
                                <span className="text-[10px] text-orange-400">Re-run to update</span>
                              )}
                              {(status === PR_STATUS.FAILED || needsReview) && (run?.error_message || pr.error_message) && (
                                <span
                                  className="text-[10px] text-red-400 truncate max-w-[160px]"
                                  title={run?.error_message || pr.error_message}
                                >
                                  {run?.error_message || pr.error_message}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-5 py-3 font-mono text-[10px] text-text-3">
                            {pr.head_sha ? (
                              <div className="flex flex-col gap-0.5">
                                <span title={pr.head_sha}>{pr.head_sha.slice(0, 7)}</span>
                                {commitMismatch && (
                                  <span className="text-orange-400" title={run.latest_head_sha}>
                                    stored: {run.head_sha?.slice(0, 7)}
                                  </span>
                                )}
                              </div>
                            ) : "—"}
                          </td>
                          <td className="px-5 py-3 text-text-3 text-xs">
                            {pr.updated_at?.split("T")[0] ?? pr.created_at?.split("T")[0] ?? "—"}
                          </td>
                          {canWrite && (
                            <td className="px-5 py-3 text-right">
                              {showViewResults ? (
                                <button
                                  type="button"
                                  onClick={() => togglePRAssessment(prNumber)}
                                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-medium text-text-2 hover:bg-surface-2 transition-colors"
                                >
                                  View Results
                                </button>
                              ) : showReanalyze || showRunAnalysis ? (
                                <button
                                  onClick={() => handleTriggerPRAnalysis(pr)}
                                  disabled={isTriggering}
                                  className="inline-flex items-center gap-1.5 rounded-md bg-accent/10 px-2.5 py-1 text-xs font-medium text-accent-2 hover:bg-accent/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                  {isTriggering ? (
                                    <><span className="h-3 w-3 animate-spin rounded-full border border-accent-2 border-t-transparent" /> Running…</>
                                  ) : (
                                    <><Rocket size={11} /> {showReanalyze ? "Re-analyze" : "Run Analysis"}</>
                                  )}
                                </button>
                              ) : showFailedOnly ? (
                                <span className="text-[10px] font-medium text-red-400">Failed</span>
                              ) : isActive ? (
                                <span className="text-[10px] text-text-3 italic">in flight…</span>
                              ) : null}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )
            ) : (
              /* ── DB-tracked fallback (no VCS connected, or live fetch failed) ── */
              !prRuns.length ? (
                <div className="py-12 text-center text-sm text-text-3">
                  No PRs tracked yet. Connect a VCS integration to list PRs, or they appear automatically via webhook.
                </div>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs uppercase tracking-wider text-text-3">
                      <th className="px-5 py-3 text-left">PR</th>
                      <th className="px-5 py-3 text-left">Title / Repo</th>
                      <th className="px-5 py-3 text-left">Status</th>
                      <th className="px-5 py-3 text-left">Commit</th>
                      <th className="px-5 py-3 text-left">Date</th>
                      {canWrite && <th className="px-5 py-3 text-right">Action</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {prRuns.map((r) => {
                      const isActive = ACTIVE_PR_STATUSES.has(r.status);
                      const isTriggering = triggeringPR === prKey(r);
                      const commitMismatch = r.head_sha && r.latest_head_sha && r.head_sha !== r.latest_head_sha;
                      const needsReview = prNeedsReview(r.status, r.analysis_quality, r.artifact_present);
                      const showViewResults = canWrite && r.status === PR_STATUS.COMPLETED && r.artifact_present === true && !needsReview;
                      const showReanalyze = canWrite && !isActive && (r.status === PR_STATUS.OUTDATED || commitMismatch);
                      const showRunAnalysis = canWrite && !isActive && !TERMINAL_ANALYZED_STATUSES.has(r.status) && (
                        r.status === PR_STATUS.NOT_RUN || r.status === PR_STATUS.FAILED
                      );
                      const showFailedOnly = r.status === PR_STATUS.COMPLETED && r.artifact_present === false;

                      return (
                        <tr key={r.id || r.pr_number} className={`hover:bg-surface-2/30 transition-colors ${isActive ? "bg-amber-500/5" : ""}`}>
                          <td className="px-5 py-3 font-mono text-xs">
                            {r.pr_url ? (
                              <a href={r.pr_url} target="_blank" rel="noopener noreferrer" className="text-accent-2 hover:underline">
                                #{r.pr_number}
                              </a>
                            ) : (
                              <span className="text-text-2">#{r.pr_number}</span>
                            )}
                          </td>
                          <td className="px-5 py-3 max-w-[240px]">
                            {r.pr_title && <div className="text-text truncate text-xs font-medium">{r.pr_title}</div>}
                            <div className="text-text-3 truncate text-[10px] font-mono">{r.repo_full_name || "—"}</div>
                            {r.pr_author && <div className="text-text-3 text-[10px]">by {r.pr_author}</div>}
                          </td>
                          <td className="px-5 py-3">
                            <div className="flex flex-col gap-1">
                              <PRStatusBadge
                                status={r.status}
                                analysisQuality={r.analysis_quality}
                                artifactPresent={r.artifact_present}
                              />
                              {commitMismatch && r.status !== PR_STATUS.OUTDATED && (
                                <span className="text-[10px] text-orange-400">New commits detected</span>
                              )}
                              {r.status === PR_STATUS.OUTDATED && (
                                <span className="text-[10px] text-orange-400">Re-run to update</span>
                              )}
                              {(r.status === PR_STATUS.FAILED || needsReview) && r.error_message && (
                                <span className="text-[10px] text-red-400 truncate max-w-[160px]" title={r.error_message}>
                                  {r.error_message}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-5 py-3 font-mono text-[10px] text-text-3">
                            {r.head_sha ? (
                              <div className="flex flex-col gap-0.5">
                                <span title={r.head_sha}>{r.head_sha.slice(0, 7)}</span>
                                {commitMismatch && (
                                  <span className="text-orange-400" title={r.latest_head_sha}>
                                    → {r.latest_head_sha?.slice(0, 7)}
                                  </span>
                                )}
                              </div>
                            ) : "—"}
                          </td>
                          <td className="px-5 py-3 text-text-3 text-xs">
                            {r.updated_at?.split("T")[0] ?? r.created_at?.split("T")[0] ?? "—"}
                          </td>
                          {canWrite && (
                            <td className="px-5 py-3 text-right">
                              {showViewResults ? (
                                <button
                                  type="button"
                                  onClick={() => togglePRAssessment(r.pr_number)}
                                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-medium text-text-2 hover:bg-surface-2 transition-colors"
                                >
                                  View Results
                                </button>
                              ) : showReanalyze || showRunAnalysis ? (
                                <button
                                  onClick={() => handleTriggerPRAnalysis(r)}
                                  disabled={isTriggering}
                                  className="inline-flex items-center gap-1.5 rounded-md bg-accent/10 px-2.5 py-1 text-xs font-medium text-accent-2 hover:bg-accent/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                  {isTriggering ? (
                                    <><span className="h-3 w-3 animate-spin rounded-full border border-accent-2 border-t-transparent" /> Running…</>
                                  ) : (
                                    <><Rocket size={11} /> {showReanalyze ? "Re-analyze" : "Run Analysis"}</>
                                  )}
                                </button>
                              ) : showFailedOnly ? (
                                <span className="text-[10px] font-medium text-red-400">Failed</span>
                              ) : isActive ? (
                                <span className="text-[10px] text-text-3 italic">in flight…</span>
                              ) : null}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )
            )}
          </div>

          {/* Analysis Results History */}
          {prListData?.assessments?.length > 0 && (
            <div className="rounded-md border border-border bg-surface overflow-hidden">
              <div className="flex items-center justify-between border-b border-border bg-surface-2/40 px-5 py-4">
                <div>
                  <h4 className="text-sm font-semibold text-text">Analysis Results History</h4>
                  <p className="mt-0.5 text-xs text-text-3">Completed threat assessments — one row per analyzed PR</p>
                </div>
                <span className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-xs text-text-3">
                  {prListData.assessments.length} record{prListData.assessments.length !== 1 ? "s" : ""}
                </span>
              </div>
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border bg-surface-2/20">
                    <th className="w-8 px-3 py-3" />
                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-text-3">PR</th>
                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-text-3">Repository</th>
                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-text-3">Recommendation</th>
                    <th className="px-5 py-3 text-right text-[11px] font-semibold uppercase tracking-wider text-text-3">New Findings</th>
                    <th className="px-5 py-3 text-right text-[11px] font-semibold uppercase tracking-wider text-text-3">Modified</th>
                    <th className="px-5 py-3 text-right text-[11px] font-semibold uppercase tracking-wider text-text-3">Mitigated</th>
                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-text-3">Assessed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/40">
                  {prListData.assessments.map((a) => {
                    const isExpanded = expandedPRAssessments.has(a.pr_number);
                    const isLoadingDetail = prAssessmentLoading[a.pr_number];
                    const detail = prAssessmentFindings[a.pr_number];
                    const totalFindings =
                      (detail?.findings?.length || 0) +
                      (detail?.modified_findings?.length || 0) +
                      (detail?.mitigated_findings?.length || 0);
                    return (
                      <React.Fragment key={a.id}>
                        <tr
                          className="group cursor-pointer transition-colors hover:bg-surface-2/40"
                          onClick={() => togglePRAssessment(a.pr_number)}
                        >
                          <td className="px-3 py-3.5 text-text-3 text-[10px]">
                            <span className={`inline-block transition-transform duration-150 ${isExpanded ? "rotate-90" : ""}`}>▶</span>
                          </td>
                          <td className="px-5 py-3.5">
                            {a.pr_url ? (
                              <a
                                href={a.pr_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className="inline-flex items-center gap-1 rounded-md border border-accent/20 bg-accent/5 px-2 py-0.5 font-mono text-xs font-semibold text-accent-2 transition-colors hover:border-accent/40 hover:bg-accent/10"
                              >
                                #{a.pr_number}
                              </a>
                            ) : (
                              <span className="font-mono text-xs text-text-2">#{a.pr_number}</span>
                            )}
                          </td>
                          <td className="max-w-[220px] px-5 py-3.5">
                            <span className="block truncate font-mono text-xs text-text-2" title={a.repo_full_name}>
                              {a.repo_full_name || "—"}
                            </span>
                          </td>
                          <td className="px-5 py-3.5">
                            <RecommendationBadge action={a.recommendation_action} />
                          </td>
                          <td className="px-5 py-3.5 text-right">
                            <FindingCount value={a.new_finding_count} type="new" />
                          </td>
                          <td className="px-5 py-3.5 text-right">
                            <FindingCount value={a.modified_finding_count} type="modified" />
                          </td>
                          <td className="px-5 py-3.5 text-right">
                            <FindingCount value={a.mitigated_count} type="mitigated" />
                          </td>
                          <td className="px-5 py-3.5 text-xs text-text-3">
                            {fmtShortDate(a.created_at)}
                          </td>
                        </tr>

                        {isExpanded && (
                          <tr>
                            <td colSpan={8} className="bg-surface-2/30 px-8 pb-5 pt-3">
                              {isLoadingDetail ? (
                                <div className="flex items-center gap-2 py-4 text-xs text-text-3">
                                  <span className="h-3 w-3 animate-spin rounded-full border-2 border-accent border-t-transparent" />
                                  Loading vulnerability details…
                                </div>
                              ) : !detail || totalFindings === 0 ? (
                                <p className="py-3 text-xs text-text-3">No vulnerability details available for this PR.</p>
                              ) : (
                                <div className="space-y-5">
                                  {[
                                    { label: "New Vulnerabilities", items: detail.findings || [], colorClass: "text-rose-400" },
                                    { label: "Modified Vulnerabilities", items: detail.modified_findings || [], colorClass: "text-amber-400" },
                                    { label: "Remediated", items: detail.mitigated_findings || [], colorClass: "text-emerald-400" },
                                  ].filter((g) => g.items.length > 0).map((group) => (
                                    <div key={group.label}>
                                      <h5 className={`mb-2 text-[11px] font-semibold uppercase tracking-wider ${group.colorClass}`}>
                                        {group.label} ({group.items.length})
                                      </h5>
                                      <div className="space-y-2">
                                        {group.items.map((f, fi) => (
                                          <PRFindingCard key={fi} finding={f} />
                                        ))}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
        );
      })()}

      {/* ======== Runs tab ======== */}
      {tab === "runs" && project && (
        <RunsTab projectId={project.id} />
      )}

      {/* ======== Modals / Dialogs ======== */}

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={handleDelete}
        title="Delete project?"
        message={`"${project.name}" will be deleted. Any running analyses will be stopped and workspace files will be removed.`}
        confirmLabel="Delete"
        danger
        loading={deleting}
      />

      <ConfirmDialog
        open={!!repoToRemove}
        onClose={() => setRepoToRemove(null)}
        onConfirm={confirmRemoveRepo}
        title="Remove repository?"
        message={`"${repoToRemove?.name}" will be unlinked from this project. Existing analysis data is preserved.`}
        confirmLabel="Remove"
        danger
      />

      <Modal open={addRepoOpen} onClose={() => setAddRepoOpen(false)} title="Add Repositories" wide>
        <div className="space-y-4">
          <p className="text-xs text-text-3">
            Select repositories from your connected VCS plugins to add to this project.
          </p>
          {vcsUnavailable ? (
            <div className="flex flex-col items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-6 py-8 text-center">
              <WifiOff size={24} className="text-amber-500" />
              <div>
                <p className="text-sm font-medium text-amber-600 dark:text-amber-400">
                  VCS integration is not connected
                </p>
                <p className="mt-1 text-xs text-text-2">
                  Connect GitHub or another VCS provider to browse and add repositories.
                </p>
              </div>
              <a
                href="/app/settings/integrations"
                className="mt-1 inline-flex items-center gap-1 rounded-md bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90"
              >
                Go to Integrations <ExternalLink size={11} />
              </a>
            </div>
          ) : (
            <RepoGroupedList
              repos={availableRepos}
              loading={loadingAvail}
              selectedKeys={new Set(selectedNewRepos.map((r) => r.full_name || r.name))}
              onToggle={toggleNewRepo}
              searchValue={repoSearch}
              onSearchChange={setRepoSearch}
              excludeKeys={linkedRepoNames}
              maxHeight="max-h-64"
              emptyNode={
                <div className="rounded-md border border-dashed border-border bg-bg/50 py-8 text-center">
                  <p className="text-sm text-text-3">No repositories found. Connect a VCS plugin first.</p>
                </div>
              }
            />
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setAddRepoOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={handleSaveRepos}
              loading={savingRepos}
              disabled={selectedNewRepos.length === 0}
            >
              Add {selectedNewRepos.length} Repo(s)
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
