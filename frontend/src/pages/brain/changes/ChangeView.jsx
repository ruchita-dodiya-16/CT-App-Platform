import React, { useEffect, useMemo, useState } from "react";
import {
  Box,
  Chip,
  CircularProgress,
  Container,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemText,
  Paper,
  Stack,
  Tooltip,
  Typography,
} from "@mui/material";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import RefreshIcon from "@mui/icons-material/Refresh";
import { useParams } from "react-router-dom";

import { getChangeTimeline } from "../brainClient.js";
import { useAuth } from "../../../auth/useAuth.js";
import ReadinessTile from "./components/ReadinessTile.jsx";
import BrainTrustScorePanel from "./components/BrainTrustScorePanel.jsx";
import ReadinessSlicePanels from "./components/ReadinessSlicePanels.jsx";

const KIND_COLOR = {
  intent: "info",
  decision: "primary",
  governance_trace: "warning",
  review: "success",
  threat: "error",
  external_intel: "warning",
  feedback: "secondary",
  agent: "info",
  verification: "info",
  incident: "error",
};

function pretty(ts) {
  return ts ? new Date(ts).toLocaleString() : "";
}

export default function ChangeView() {
  const { changeId } = useParams();
  const { user } = useAuth();
  const orgId = user?.orgId ?? user?.org_id;
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);

  async function refresh() {
    setLoading(true);
    setErr(null);
    try {
      const tl = await getChangeTimeline(changeId, orgId);
      setData(tl);
    } catch (e) {
      setErr(e.message ?? "failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, [changeId, orgId]);

  // The brain assembler returns the change + timeline nested under
  // ``extras`` (the rest of the response describes the assembler pipeline
  // itself). Older formats kept them at the top level, so fall back.
  const change = data?.extras?.change ?? data?.change ?? null;
  const events = data?.extras?.timeline ?? data?.events ?? data?.timeline ?? data?.items ?? [];
  // Phase 2D: change_view now also emits a typed BrainContextBundle
  // under ``extras.bundle``. We feed that to the new readiness panels
  // (operating window, customer rail, commitment guardrail, performance,
  // canary) and to the Brain Trust Score widget. Hidden gracefully when
  // the slice is empty.
  const bundle = data?.extras?.bundle ?? null;
  const readiness = data?.extras?.readiness ?? null;

  // Derive a human-friendly heading (PR #N · repo) from the new ``display``
  // block when brain-api projects it; fall back to title; keep change_id
  // only as a tiny secondary line so users see meaningful identifiers.
  const display = useMemo(() => {
    const d = change?.display ?? {};
    const payload = change?.payload ?? {};
    const pr =
      d.pr_number ?? payload.pr_number ?? null;
    const repo = d.repo ?? payload.repo_name ?? payload.repo ?? null;
    const title = d.title ?? payload.title ?? null;
    const prUrl = d.pr_url ?? payload.pr_url ?? null;
    let headline;
    if (d.headline) headline = d.headline;
    else if (pr && repo) headline = `PR #${pr} · ${repo}`;
    else if (pr) headline = `PR #${pr}`;
    else headline = title || "Change";
    return { headline, title, prUrl, shortId: (changeId || "").slice(-6) };
  }, [change, changeId]);

  const copyChangeId = () => {
    if (changeId && navigator?.clipboard) {
      navigator.clipboard.writeText(changeId).catch(() => {});
    }
  };


  return (
    <Container maxWidth="lg" sx={{ py: 3 }}>
      <Stack direction="row" alignItems="center" spacing={2} sx={{ mb: 2 }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Stack direction="row" alignItems="center" spacing={1}>
            <Typography variant="h5" sx={{ fontWeight: 600 }} noWrap>
              {display.headline}
            </Typography>
            {display.prUrl && (
              <Tooltip title="Open PR in new tab">
                <IconButton
                  size="small"
                  component="a"
                  href={display.prUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="Open PR in new tab"
                >
                  <OpenInNewIcon fontSize="small" />
                </IconButton>
              </Tooltip>
            )}
          </Stack>
          {display.title && display.title !== display.headline && (
            <Typography variant="body2" color="text.secondary" noWrap>
              {display.title}
            </Typography>
          )}
          {display.shortId && (
            <Tooltip title={`Internal id: ${changeId} — click to copy`}>
              <Box
                component="span"
                onClick={copyChangeId}
                sx={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 0.5,
                  mt: 0.25,
                  cursor: "pointer",
                  color: "text.disabled",
                  fontFamily: "ui-monospace, monospace",
                  fontSize: 10,
                  letterSpacing: 0.4,
                }}
              >
                <ContentCopyIcon sx={{ fontSize: 12 }} />
                {display.shortId}
              </Box>
            </Tooltip>
          )}
        </Box>
        <IconButton onClick={refresh} disabled={loading}>
          <RefreshIcon />
        </IconButton>
      </Stack>

      {loading && <CircularProgress size={24} />}
      {err && <Typography color="error">{err}</Typography>}

      <ReadinessTile change={change} />

      <BrainTrustScorePanel readiness={readiness} change={change} />

      <ReadinessSlicePanels bundle={bundle} />

      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Typography variant="subtitle2" gutterBottom>
          Summary
        </Typography>
        <Stack direction="row" spacing={2} flexWrap="wrap">
          <Chip label={`status: ${change?.payload?.status ?? "—"}`} />
          <Chip label={`origin: ${change?.payload?.origin ?? "—"}`} />
          <Chip label={`owner: ${change?.payload?.primary_owner ?? "—"}`} />
          <Chip label={`risks: ${change?.payload?.risk_count ?? 0}`} />
          <Chip label={`decisions: ${change?.payload?.decision_count ?? 0}`} />
          <Chip label={`agent actions: ${change?.payload?.agent_action_count ?? 0}`} />
          <Chip label={`verifications: ${change?.payload?.verification_count ?? 0}`} />
        </Stack>
      </Paper>

      <Paper variant="outlined">
        <Typography variant="subtitle2" sx={{ p: 2 }}>
          Timeline
        </Typography>
        <Divider />
        <List dense>
          {events.map((ev, i) => (
            <ListItem key={ev.id ?? i} alignItems="flex-start">
              <Chip
                size="small"
                label={ev.type ?? ev.atom_type ?? "atom"}
                color={KIND_COLOR[ev.type] || "default"}
                sx={{ mr: 2, mt: 0.5, minWidth: 110 }}
              />
              <ListItemText
                primary={
                  <Box>
                    <Typography variant="body2" component="span" sx={{ fontWeight: 500 }}>
                      {ev.display?.headline ||
                        ev.payload?.title ||
                        ev.payload?.summary ||
                        ev.summary ||
                        ev.display?.title ||
                        ev.atom_id ||
                        ev.id ||
                        "(unnamed event)"}
                    </Typography>
                    <Typography
                      variant="caption"
                      component="span"
                      sx={{ ml: 1 }}
                      color="text.secondary"
                    >
                      {pretty(ev.event_time || ev.timestamp)}
                    </Typography>
                  </Box>
                }
                secondary={
                  ev.display?.actor ||
                  ev.display?.reviewer ||
                  ev.payload?.actor ||
                  ev.payload?.surface ||
                  ""
                }
              />
            </ListItem>
          ))}
          {events.length === 0 && !loading && (
            <ListItem>
              <ListItemText
                primary={
                  <Typography color="text.secondary">No events yet.</Typography>
                }
              />
            </ListItem>
          )}
        </List>
      </Paper>
    </Container>
  );
}
