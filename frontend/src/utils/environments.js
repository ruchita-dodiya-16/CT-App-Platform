/**
 * Shared environment utilities.
 *
 * DEFAULT_ENVS        — the four built-in environments.
 * ENV_COLOR_PALETTE   — 8 color slots auto-assigned to custom environments.
 * enrichEnvironments  — merges a raw API response [{value,label}] list with
 *                       display colors so every consumer gets a fully-decorated
 *                       env object.
 */

export const DEFAULT_ENVS = [
  {
    value: "development",
    label: "Development",
    dot:  "bg-blue-400",
    text: "text-blue-400",
    cls:  "border-blue-500/30 bg-blue-500/10 text-blue-400",
    isDefault: true,
  },
  {
    value: "staging",
    label: "Staging",
    dot:  "bg-amber-400",
    text: "text-amber-400",
    cls:  "border-amber-500/30 bg-amber-500/10 text-amber-400",
    isDefault: true,
  },
  {
    value: "production",
    label: "Production",
    dot:  "bg-emerald-400",
    text: "text-emerald-400",
    cls:  "border-emerald/30 bg-emerald/10 text-emerald",
    isDefault: true,
  },
  {
    value: "testing",
    label: "Testing",
    dot:  "bg-purple-400",
    text: "text-purple-400",
    cls:  "border-purple-500/30 bg-purple-500/10 text-purple-400",
    isDefault: true,
  },
];

/**
 * 8-slot color palette rotated for user-created environments.
 * Each slot covers: dot class, text class, full badge class.
 */
export const ENV_COLOR_PALETTE = [
  { dot: "bg-cyan-400",    text: "text-cyan-400",    cls: "border-cyan-500/30 bg-cyan-500/10 text-cyan-400" },
  { dot: "bg-rose-400",    text: "text-rose-400",    cls: "border-rose-500/30 bg-rose-500/10 text-rose-400" },
  { dot: "bg-orange-400",  text: "text-orange-400",  cls: "border-orange-500/30 bg-orange-500/10 text-orange-400" },
  { dot: "bg-teal-400",    text: "text-teal-400",    cls: "border-teal-500/30 bg-teal-500/10 text-teal-400" },
  { dot: "bg-indigo-400",  text: "text-indigo-400",  cls: "border-indigo-500/30 bg-indigo-500/10 text-indigo-400" },
  { dot: "bg-pink-400",    text: "text-pink-400",    cls: "border-pink-500/30 bg-pink-500/10 text-pink-400" },
  { dot: "bg-lime-400",    text: "text-lime-400",    cls: "border-lime-500/30 bg-lime-500/10 text-lime-400" },
  { dot: "bg-sky-400",     text: "text-sky-400",     cls: "border-sky-500/30 bg-sky-500/10 text-sky-400" },
];

/**
 * Full 12-color picker palette — 8 palette colors + 4 default semantic colors.
 * Used in the Manage Environments color picker UI.  Index 0-11.
 */
export const FULL_COLOR_PALETTE = [
  ...ENV_COLOR_PALETTE,
  { dot: "bg-blue-400",    text: "text-blue-400",    cls: "border-blue-500/30 bg-blue-500/10 text-blue-400" },
  { dot: "bg-amber-400",   text: "text-amber-400",   cls: "border-amber-500/30 bg-amber-500/10 text-amber-400" },
  { dot: "bg-emerald-400", text: "text-emerald-400", cls: "border-emerald-500/30 bg-emerald-500/10 text-emerald-400" },
  { dot: "bg-purple-400",  text: "text-purple-400",  cls: "border-purple-500/30 bg-purple-500/10 text-purple-400" },
];

/**
 * Merge a raw API environments list [{value, label, colorIndex?}] with display
 * colors.
 *
 * - Default envs use their fixed semantic color UNLESS a `colorIndex` override
 *   was stored server-side (from the color picker in Manage Environments).
 * - Custom envs use the FULL_COLOR_PALETTE by their stored / auto-assigned
 *   colorIndex.
 *
 * Returns a fully-decorated array ready for rendering.
 */
export function enrichEnvironments(apiEnvs = []) {
  const defaultMap = Object.fromEntries(DEFAULT_ENVS.map((e) => [e.value, e]));
  let customCount = 0;

  return apiEnvs.map((env) => {
    const isDefault = !!defaultMap[env.value];

    // If a colorIndex override is stored, apply it from FULL_COLOR_PALETTE
    if (env.colorIndex != null) {
      const paletteIdx = env.colorIndex % FULL_COLOR_PALETTE.length;
      const colors = FULL_COLOR_PALETTE[paletteIdx];
      return {
        value:      env.value,
        label:      env.label || (defaultMap[env.value]?.label ?? env.value),
        isDefault,
        colorIndex: paletteIdx,
        ...colors,
      };
    }

    // Default envs with no override: use their fixed semantic color
    if (isDefault) return defaultMap[env.value];

    // Custom envs with no colorIndex: auto-assign from palette
    const paletteIdx = customCount % ENV_COLOR_PALETTE.length;
    customCount++;
    const colors = ENV_COLOR_PALETTE[paletteIdx];
    return {
      value:      env.value,
      label:      env.label,
      isDefault:  false,
      colorIndex: paletteIdx,
      ...colors,
    };
  });
}

/**
 * Slugify a human-readable label into a value key.
 * "My Custom Env" → "my-custom-env"
 */
export function slugifyEnv(label) {
  return label
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 50);
}
