import React, { useEffect, useMemo, useState } from "react";
import {
  Box,
  Chip,
  Container,
  IconButton,
  MenuItem,
  Paper,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import RefreshIcon from "@mui/icons-material/Refresh";
import { useNavigate } from "react-router-dom";

import { listChanges, FLAGS } from "../brainClient.js";
import { useAuth } from "../../../auth/useAuth.js";
import { usePermissionContext } from "../../../contexts/PermissionContext.jsx";
import { formatDateTime } from "../../../utils/audit.js";
import { fmtReadinessScore } from "../../../utils/formatters.js";

const STATUS_OPTIONS = [
  "all",
  "intent",
  "planning",
  "implementing",
  "reviewing",
  "deployed",
  "incident_open",
  "closed",
];

const BAND_COLOR = { ready: "success", warn: "warning", blocked: "error" };

// Brain stores `payload.status` as snake_case enum values; MUI Chip colors are
// limited so we coerce to the closest semantic match.
const STATUS_COLOR = {
  intent: "default",
  planning: "info",
  implementing: "info",
  reviewing: "warning",
  deployed: "success",
  incident_open: "error",
  closed: "default",
};

function statusLabel(status) {
  if (!status) return "—";
  return status.replace(/_/g, " ");
}

function whyBlocked(row) {
  const missing = Array.isArray(row.readiness_missing_signals)
    ? row.readiness_missing_signals.filter(Boolean)
    : [];
  const details = [];
  if (row.readiness_has_critical_risk) details.push("critical risk");
  if (row.readiness_blocker) details.push(row.readiness_blocker);
  if (missing.length) details.push(`missing: ${missing.slice(0, 2).join(", ")}`);
  if (typeof row.readiness_confidence === "number") {
    details.push(`confidence ${Math.round(row.readiness_confidence * 100)}%`);
  }
  if (details.length) return details.join(" · ");
  if (row.readiness_band === "blocked") return "Blocked, reason not yet available";
  if (row.readiness_band === "warn") return "Warning, reason not yet available";
  return "—";
}

function ChangeCell({ row, onOpen }) {
  // PR badge (preferred) → repo · branch → display_title fallback.
  const pr = row.pr_number;
  const repo = row.repo_name;
  const branch = row.branch;
  const url = row.url;
  return (
    <Stack direction="row" alignItems="center" spacing={1}>
      <Box
        sx={{
          minWidth: 0,
          display: "flex",
          flexDirection: "column",
          cursor: "pointer",
        }}
        onClick={onOpen}
      >
        {pr ? (
          <Stack direction="row" alignItems="center" spacing={0.75}>
            <Box
              component="span"
              sx={{
                bgcolor: "primary.main",
                color: "primary.contrastText",
                px: 0.75,
                py: 0.1,
                borderRadius: 1,
                fontWeight: 600,
                fontSize: 12,
                lineHeight: 1.4,
              }}
            >
              #{pr}
            </Box>
            {repo && (
              <Typography variant="caption" color="text.secondary" sx={{ minWidth: 0 }}>
                {repo}
              </Typography>
            )}
          </Stack>
        ) : repo ? (
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {repo}
            {branch ? ` · ${branch}` : ""}
          </Typography>
        ) : (
          <Typography variant="body2" sx={{ fontWeight: 500 }} noWrap>
            {row.display_title || "(untitled)"}
          </Typography>
        )}
        {row.short_id && (
          <Tooltip title={row.change_id} placement="bottom-start">
            <Typography
              variant="caption"
              color="text.disabled"
              sx={{ fontFamily: "ui-monospace, monospace", fontSize: 10 }}
            >
              …{row.short_id}
            </Typography>
          </Tooltip>
        )}
      </Box>
      {url && (
        <Tooltip title="Open PR in new tab">
          <IconButton
            size="small"
            component="a"
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            aria-label="Open PR in new tab"
          >
            <OpenInNewIcon fontSize="inherit" sx={{ fontSize: 14 }} />
          </IconButton>
        </Tooltip>
      )}
    </Stack>
  );
}

export default function ChangesList() {
  const { user } = useAuth();
  const orgId = user?.orgId ?? user?.org_id;
  const { canAccessRepo, repoAccessMode } = usePermissionContext();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const navigate = useNavigate();

  async function refresh() {
    setLoading(true);
    setErr(null);
    try {
      const data = await listChanges({
        orgId,
        status: statusFilter === "all" ? undefined : statusFilter,
      });
      // API always returns an envelope {enabled, items, ...}.
      // Guard: if enabled=false or items is missing, show the message and
      // keep items as an empty array so .map() never receives a plain object.
      if (data?.enabled === false) {
        setErr(data?.message ?? "Governance change tracking is not enabled.");
      }
      const nextItems = data?.items;
      setItems(Array.isArray(nextItems) ? nextItems : []);
    } catch (e) {
      setErr(e.message ?? "failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, statusFilter]);

  const filtered = useMemo(() => {
    // Repo RBAC defense in depth (plan §4.4): the platform middleware
    // already enforces the allowlist on the wire, but we also strip
    // anything that slipped through (e.g. mid-rollout caches) so the UI
    // never shows a row the user cannot click into.
    const rows = Array.isArray(items) ? items : [];
    const scoped =
      repoAccessMode === "allowlist"
        ? rows.filter((row) => canAccessRepo(row.repo_name))
        : rows;
    if (!search) return scoped;
    const q = search.toLowerCase();
    return scoped.filter((row) => {
      const pr = row.pr_number ? String(row.pr_number) : "";
      const haystack = [
        pr,
        pr ? `#${pr}` : "",
        row.display_title,
        row.title,
        row.repo_name,
        row.owner,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [items, search, repoAccessMode, canAccessRepo]);

  if (!FLAGS.enabled) {
    return (
      <Container sx={{ py: 4 }}>
        <Typography>Brain features disabled (set VITE_BRAIN_ENABLED=true).</Typography>
      </Container>
    );
  }

  return (
    <Container maxWidth="xl" sx={{ py: 3 }}>
      <Stack direction="row" alignItems="center" spacing={2} sx={{ mb: 2 }}>
        <Typography variant="h5" sx={{ flex: 1, fontWeight: 600 }}>
          Changes
        </Typography>
        <Select
          size="small"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          {STATUS_OPTIONS.map((s) => (
            <MenuItem key={s} value={s}>
              {s}
            </MenuItem>
          ))}
        </Select>
        <TextField
          size="small"
          placeholder="Search PR / title / repo / owner"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <IconButton onClick={refresh} disabled={loading}>
          <RefreshIcon />
        </IconButton>
      </Stack>
      {err && (
        <Box sx={{ color: "error.main", mb: 2 }}>
          <Typography variant="body2">Error: {err}</Typography>
        </Box>
      )}
      <TableContainer component={Paper} variant="outlined">
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Change</TableCell>
              <TableCell>Title</TableCell>
              <TableCell>Status</TableCell>
              <TableCell>Owner</TableCell>
              <TableCell align="right">Risks</TableCell>
              <TableCell align="right">Decisions</TableCell>
              <TableCell align="center">Readiness</TableCell>
              <TableCell>Why blocked</TableCell>
              <TableCell>Updated</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {filtered.map((row) => {
              const onOpen = () => navigate(`/brain/changes/${row.change_id}`);
              const status = row.status;
              const blocker = whyBlocked(row);
              return (
                <TableRow
                  key={row.change_id}
                  data-change-id={row.change_id}
                  hover
                  sx={{ cursor: "pointer" }}
                >
                  <TableCell onClick={(e) => e.stopPropagation()}>
                    <ChangeCell row={row} onOpen={onOpen} />
                  </TableCell>
                  <TableCell onClick={onOpen}>
                    {row.display_title || "(untitled)"}
                  </TableCell>
                  <TableCell onClick={onOpen}>
                    {status ? (
                      <Chip
                        size="small"
                        color={STATUS_COLOR[status] || "default"}
                        label={statusLabel(status)}
                        sx={{ textTransform: "capitalize" }}
                      />
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell onClick={onOpen}>{row.owner || "—"}</TableCell>
                  <TableCell align="right" onClick={onOpen}>
                    {row.risk_count ?? 0}
                  </TableCell>
                  <TableCell align="right" onClick={onOpen}>
                    {row.decision_count ?? 0}
                  </TableCell>
                  <TableCell align="center" onClick={onOpen}>
                    <Chip
                      size="small"
                      color={BAND_COLOR[row.readiness_band] || "default"}
                      label={`${fmtReadinessScore(row.readiness_score)} ${row.readiness_band ?? ""}`.trim()}
                    />
                  </TableCell>
                  <TableCell onClick={onOpen} sx={{ maxWidth: 280 }}>
                    <Tooltip title={blocker}>
                      <Typography variant="body2" noWrap color={blocker === "—" ? "text.secondary" : "text.primary"}>
                        {blocker}
                      </Typography>
                    </Tooltip>
                  </TableCell>
                  <TableCell onClick={onOpen}>
                    {formatDateTime(row.last_event_at)}
                  </TableCell>
                </TableRow>
              );
            })}
            {filtered.length === 0 && !loading && (
              <TableRow>
                <TableCell colSpan={9} align="center">
                  <Typography variant="body2" color="text.secondary" sx={{ py: 2 }}>
                    No Changes ingested yet for this org. Connect a repository to start
                    tracking AI-assisted PRs.
                  </Typography>
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </TableContainer>
    </Container>
  );
}
