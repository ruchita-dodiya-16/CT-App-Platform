/**
 * useEnvironments — fetches, caches, and manages the org's environment list.
 *
 * Returns:
 *   environments              {object[]}   Enriched env objects ready for rendering.
 *   loading                   {boolean}
 *   saving                    {boolean}
 *   addEnvironment(label)                  Adds a custom env, PATCHes API.
 *   removeEnvironment(value)               Removes a custom env, PATCHes API.
 *   reorderEnvironments(newValues)         Saves a new display order (full value[]).
 *   updateEnvironmentColor(value, index)   Saves a palette color override for any env.
 */

import { useState, useEffect, useCallback } from "react";
import { organizationsAPI } from "../services/api.js";
import { enrichEnvironments, slugifyEnv, ENV_COLOR_PALETTE, DEFAULT_ENVS } from "../utils/environments.js";

export function useEnvironments(orgId) {
  const [rawEnvs, setRawEnvs]   = useState(null); // null = not loaded yet
  const [loading, setLoading]   = useState(false);
  const [saving,  setSaving]    = useState(false);

  // Fetch on mount / orgId change
  useEffect(() => {
    if (!orgId) return;
    let cancelled = false;
    setLoading(true);
    organizationsAPI
      .listEnvironments(orgId)
      .then((res) => { if (!cancelled) setRawEnvs(res?.environments || []); })
      .catch(() => { if (!cancelled) setRawEnvs([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [orgId]);

  // Derive custom list (non-defaults) from raw list.
  const customEnvs = rawEnvs
    ? rawEnvs.filter((e) => !["development", "staging", "production", "testing"].includes(e.value))
    : [];

  const addEnvironment = useCallback(
    async (label) => {
      if (!orgId || !label.trim()) return;
      const value = slugifyEnv(label);
      if ((rawEnvs || []).find((e) => e.value === value)) return; // already exists
      const colorIndex = customEnvs.length % ENV_COLOR_PALETTE.length;
      const next = [...customEnvs, { value, label: label.trim(), colorIndex }];
      setSaving(true);
      try {
        const res = await organizationsAPI.updateEnvironments(orgId, next);
        setRawEnvs(res?.environments || []);
      } finally {
        setSaving(false);
      }
    },
    [orgId, rawEnvs, customEnvs],
  );

  const removeEnvironment = useCallback(
    async (value) => {
      if (!orgId) return;
      const next = customEnvs.filter((e) => e.value !== value);
      setSaving(true);
      try {
        const res = await organizationsAPI.updateEnvironments(orgId, next);
        setRawEnvs(res?.environments || []);
      } finally {
        setSaving(false);
      }
    },
    [orgId, customEnvs],
  );

  const reorderEnvironments = useCallback(
    async (orderedValues) => {
      if (!orgId) return;
      setSaving(true);
      try {
        const res = await organizationsAPI.reorderEnvironments(
          orgId,
          customEnvs,
          orderedValues,
        );
        setRawEnvs(res?.environments || []);
      } finally {
        setSaving(false);
      }
    },
    [orgId, customEnvs],
  );

  // Build the current ordered env values and color overrides map from rawEnvs.
  const currentOrder = rawEnvs ? rawEnvs.map((e) => e.value) : [];
  const currentColorOverrides = rawEnvs
    ? Object.fromEntries(
        rawEnvs
          .filter((e) => e.colorIndex != null)
          .map((e) => [e.value, e.colorIndex]),
      )
    : {};

  const updateEnvironmentColor = useCallback(
    async (value, colorIndex) => {
      if (!orgId) return;
      const next = { ...currentColorOverrides };
      if (colorIndex == null) {
        delete next[value]; // reset to default semantic color
      } else {
        next[value] = colorIndex;
      }
      // Update colorIndex in custom envs list as well for consistency
      const nextCustom = customEnvs.map((e) =>
        e.value === value ? { ...e, colorIndex } : e,
      );
      setSaving(true);
      try {
        const res = await organizationsAPI.updateEnvironmentColor(
          orgId,
          nextCustom,
          currentOrder,
          next,
        );
        setRawEnvs(res?.environments || []);
      } finally {
        setSaving(false);
      }
    },
    [orgId, customEnvs, currentColorOverrides, currentOrder],
  );

  return {
    environments: rawEnvs ? enrichEnvironments(rawEnvs) : null,
    loading,
    saving,
    addEnvironment,
    removeEnvironment,
    reorderEnvironments,
    updateEnvironmentColor,
  };
}
