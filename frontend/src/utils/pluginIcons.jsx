import React, { useState } from "react";
import {
  MessageSquare,
  SquareKanban,
  Terminal,
  Rocket,
  Puzzle,
  GitBranch,
  BookOpen,
  Layers,
} from "lucide-react";
import { API_BASE_URL } from "../services/api.js";

/**
 * Fallback set for plugins that need a light background tile.
 * Manifest-driven plugins use `icon_needs_light_bg` from the API;
 * this set is only consulted when the manifest field is absent.
 */
const PLUGIN_IDS_NEED_LIGHT_BG = new Set([
  "github",
  "jira",
  "linear",
  "azure_devops",
  "confluence",
]);

const FALLBACK_ICONS = {
  github: Puzzle,
  azure_devops: Puzzle,
  slack: MessageSquare,
  jira: SquareKanban,
  linear: SquareKanban,
  confluence: BookOpen,
  notion: BookOpen,
  cursor: Terminal,
  claude_code: Terminal,
  atlassian_forge: Layers,
};

const PLUGIN_COLORS = {
  github: "text-text",
  azure_devops: "text-cyan",
  slack: "text-emerald",
  jira: "text-accent-2",
  linear: "text-text-2",
  confluence: "text-accent-2",
  notion: "text-text",
  cursor: "text-violet",
  claude_code: "text-amber",
  atlassian_forge: "text-accent-2",
};

export const CATEGORY_LABELS = {
  platform: "Platform Integrations",
  version_control: "Version Control",
  ide: "IDE Extensions",
  chat: "Chat",
  ticket_orchestration: "Tickets",
  knowledge_base: "Knowledge Base",
  deployment: "Deployment",
};

export const CATEGORY_ORDER = [
  "platform",
  "version_control",
  "ide",
  "chat",
  "ticket_orchestration",
  "knowledge_base",
  "deployment",
];

export const CATEGORY_ICONS = {
  platform: Layers,
  version_control: GitBranch,
  ide: Terminal,
  chat: MessageSquare,
  ticket_orchestration: SquareKanban,
  knowledge_base: BookOpen,
  deployment: Rocket,
};

export function getPluginIcon(pluginId) {
  return FALLBACK_ICONS[pluginId] || Puzzle;
}

export function getPluginColor(pluginId) {
  return PLUGIN_COLORS[pluginId] || "text-text-2";
}

/**
 * Resolve icon_url (relative path from API) to a full URL.
 * e.g. "/static/plugin-icons/slack.svg" → "http://localhost/api/static/plugin-icons/slack.svg"
 */
function resolveIconUrl(iconUrl) {
  if (!iconUrl) return null;
  if (iconUrl.startsWith("http://") || iconUrl.startsWith("https://")) return iconUrl;
  return `${API_BASE_URL}${iconUrl}`;
}

/**
 * Server-driven plugin icon.
 *
 * Renders `plugin.icon_url` from the API as an `<img>`, prefixed with
 * the API base URL so it works in every environment (local dev, staging,
 * production) without a Vite proxy.
 *
 * Falls back to a Lucide icon if the image can't load.
 *
 * Usage:
 *   <PluginIcon plugin={plugin} size={20} />
 *   <PluginIcon iconUrl="/static/plugin-icons/slack.svg" pluginId="slack" size={20} />
 */
export function PluginIcon({
  plugin,
  iconUrl,
  pluginId,
  size = 20,
  className = "",
  /** Override automatic light tile (e.g. false to disable) */
  lightBackground,
}) {
  const [imgFailed, setImgFailed] = useState(false);
  const rawUrl = iconUrl || plugin?.icon_url;
  const fullUrl = resolveIconUrl(rawUrl);
  const id = pluginId || plugin?.id;

  const manifestLightBg = plugin?.icon_needs_light_bg;
  const useLightBg =
    lightBackground !== undefined
      ? lightBackground
      : manifestLightBg !== undefined
        ? !!manifestLightBg
        : id && PLUGIN_IDS_NEED_LIGHT_BG.has(id);

  const lightTileClass =
    "inline-flex shrink-0 items-center justify-center rounded-md bg-white p-1.5 shadow-[inset_0_0_0_1px_rgba(0,0,0,0.06)] dark:bg-zinc-100";

  const wrapIfLightBg = (node) =>
    useLightBg ? <span className={`${lightTileClass} ${className}`}>{node}</span> : node;

  if (fullUrl && !imgFailed) {
    const img = (
      <img
        src={fullUrl}
        alt={plugin?.display_name || plugin?.name || id || ""}
        width={size}
        height={size}
        className={`shrink-0 object-contain ${useLightBg ? "" : className}`}
        onError={() => setImgFailed(true)}
      />
    );
    return wrapIfLightBg(img);
  }

  const FallbackIcon = getPluginIcon(id);
  const colorClass = getPluginColor(id);
  const fallback = (
    <FallbackIcon size={size} className={`shrink-0 ${colorClass} ${useLightBg ? "" : className}`} />
  );
  return wrapIfLightBg(fallback);
}

/**
 * Build category labels and order from the API categories array.
 * Falls back to the static CATEGORY_LABELS/CATEGORY_ORDER when
 * the API response doesn't include categories.
 */
export function buildCategoryMeta(apiCategories) {
  if (!apiCategories || !Array.isArray(apiCategories) || apiCategories.length === 0) {
    return { labels: CATEGORY_LABELS, order: CATEGORY_ORDER, icons: CATEGORY_ICONS };
  }
  const labels = {};
  const order = [];
  for (const cat of apiCategories) {
    labels[cat.key] = cat.label;
    order.push(cat.key);
  }
  return { labels: { ...CATEGORY_LABELS, ...labels }, order, icons: CATEGORY_ICONS };
}

export { FALLBACK_ICONS as PLUGIN_ICONS, PLUGIN_COLORS };
