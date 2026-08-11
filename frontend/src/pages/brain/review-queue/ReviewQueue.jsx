import React, { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Container,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";

import { listReviewQueue, decideReview } from "../brainClient.js";
import { useAuth } from "../../../auth/useAuth.js";

export default function ReviewQueue() {
  const { user } = useAuth();
  const orgId = user?.orgId ?? user?.org_id;
  const reviewer = user?.email ?? "you";
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [disabledReason, setDisabledReason] = useState("");

  const refresh = useCallback(async function refresh() {
    if (!orgId) return;
    setLoading(true);
    setMessage("");
    setDisabledReason("");
    try {
      const data = await listReviewQueue({ orgId });
      if (data?.enabled === false) {
        const reason =
          data.reason ||
          data.disabled_reason ||
          data.status ||
          data.error_code ||
          data.source_status ||
          "";
        setItems([]);
        setMessage(data.message || "Review queue is not available in this environment.");
        setDisabledReason(reason ? `Reason: ${reason}` : "Reason: feature flag, permission, org context, or upstream Brain availability.");
        console.warn("Review queue disabled", { reason, response: data });
        return;
      }
      const nextItems = Array.isArray(data?.items)
        ? data.items
        : Array.isArray(data)
          ? data
          : [];
      setItems(nextItems);
    } catch (err) {
      setItems([]);
      setMessage(err?.message || "Failed to load the review queue.");
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  async function decide(atom, status) {
    await decideReview(atom.atom_id, { orgId, status, reviewer });
    refresh();
  }

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Group by atom_type for triage UX.
  const safeItems = Array.isArray(items) ? items : [];
  const grouped = safeItems.reduce((acc, it) => {
    (acc[it.atom_type] = acc[it.atom_type] || []).push(it);
    return acc;
  }, {});
  const isDisabled = Boolean(disabledReason);

  return (
    <Container maxWidth="xl" sx={{ py: 3 }}>
      <Typography variant="h5" sx={{ mb: 2, fontWeight: 600 }}>
        Review queue
      </Typography>
      {message && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {message}
          {disabledReason && (
            <Typography variant="caption" sx={{ display: "block", mt: 0.5 }}>
              {disabledReason}
            </Typography>
          )}
        </Alert>
      )}
      {Object.keys(grouped).length === 0 && !loading && !isDisabled && (
        <Paper variant="outlined" sx={{ p: 3 }}>
          <Typography sx={{ fontWeight: 600 }}>No items need review right now.</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            Brain is enabled, but it has not flagged any low-confidence atoms for human review.
          </Typography>
        </Paper>
      )}
      {Object.entries(grouped).map(([atype, rows]) => (
        <Paper key={atype} variant="outlined" sx={{ mb: 3 }}>
          <Typography variant="subtitle2" sx={{ p: 2 }}>
            {atype} ({rows.length})
          </Typography>
          <TableContainer>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Atom</TableCell>
                  <TableCell>Summary</TableCell>
                  <TableCell>Change</TableCell>
                  <TableCell align="right">Confidence</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((it) => (
                  <TableRow key={it.atom_id}>
                    <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{it.atom_id}</TableCell>
                    <TableCell>{it.summary || "—"}</TableCell>
                    <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>
                      {it.change_id || "—"}
                    </TableCell>
                    <TableCell align="right">
                      {(it.confidence ?? 0).toFixed(2)}
                    </TableCell>
                    <TableCell align="right">
                      <Stack direction="row" spacing={1} justifyContent="flex-end">
                        <Button size="small" variant="outlined" color="success" onClick={() => decide(it, "confirmed")}>
                          Confirm
                        </Button>
                        <Button size="small" variant="outlined" color="error" onClick={() => decide(it, "rejected")}>
                          Reject
                        </Button>
                        <Button size="small" onClick={() => decide(it, "skipped")}>
                          Skip
                        </Button>
                      </Stack>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </Paper>
      ))}
    </Container>
  );
}
