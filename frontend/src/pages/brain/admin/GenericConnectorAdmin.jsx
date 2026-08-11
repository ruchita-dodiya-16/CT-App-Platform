import React, { useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Container,
  MenuItem,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";

import {
  listConnectors,
  promoteConnector,
  uploadConnectorYaml,
} from "../brainClient.js";
import { useAuth } from "../../../auth/useAuth.js";

export default function GenericConnectorAdmin() {
  const { user } = useAuth();
  const orgId = user?.orgId ?? user?.org_id;
  const [items, setItems] = useState([]);
  const [yaml, setYaml] = useState(EXAMPLE);
  const [configId, setConfigId] = useState("my_connector");
  const [mode, setMode] = useState("dry_run");
  const [status, setStatus] = useState(null);

  async function refresh() {
    if (!orgId) return;
    const data = await listConnectors({ orgId });
    setItems(data?.items ?? data ?? []);
  }
  useEffect(() => {
    refresh();
  }, [orgId]);

  async function upload() {
    if (!orgId) return;
    setStatus(null);
    try {
      const r = await uploadConnectorYaml({ orgId, configId, yaml, mode });
      setStatus({ type: "success", text: `Uploaded ${r?.config_id ?? configId} (${r?.mode ?? mode})` });
      refresh();
    } catch (e) {
      setStatus({ type: "error", text: e?.response?.data?.detail || e.message });
    }
  }

  async function promote(cid) {
    if (!orgId) return;
    await promoteConnector({ orgId, configId: cid });
    refresh();
  }

  return (
    <Container maxWidth="lg" sx={{ py: 3 }}>
      <Typography variant="h5" sx={{ mb: 2, fontWeight: 600 }}>
        Generic connectors (admin)
      </Typography>
      <Paper variant="outlined" sx={{ p: 2, mb: 3 }}>
        <Stack spacing={2}>
          <Stack direction="row" spacing={2}>
            <TextField
              label="config_id"
              size="small"
              value={configId}
              onChange={(e) => setConfigId(e.target.value)}
            />
            <TextField
              select
              label="mode"
              size="small"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
              sx={{ minWidth: 140 }}
            >
              <MenuItem value="dry_run">dry_run</MenuItem>
              <MenuItem value="live">live</MenuItem>
            </TextField>
            <Button variant="contained" onClick={upload}>
              Upload + validate
            </Button>
          </Stack>
          <TextField
            multiline
            rows={14}
            label="YAML"
            value={yaml}
            onChange={(e) => setYaml(e.target.value)}
            sx={{ fontFamily: "ui-monospace, monospace" }}
          />
          {status && <Alert severity={status.type}>{status.text}</Alert>}
        </Stack>
      </Paper>
      <Typography variant="subtitle1" sx={{ mb: 1 }}>
        Configured
      </Typography>
      {items.map((it) => (
        <Paper key={it.config_id} variant="outlined" sx={{ p: 2, mb: 1 }}>
          <Stack direction="row" alignItems="center" spacing={2}>
            <Box sx={{ flex: 1 }}>
              <Typography sx={{ fontFamily: "ui-monospace, monospace" }}>
                {it.config_id}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                mode: {it.mode} · transport: {it.config?.transport}
              </Typography>
            </Box>
            {it.mode !== "live" && (
              <Button onClick={() => promote(it.config_id)} variant="outlined">
                Promote to live
              </Button>
            )}
          </Stack>
        </Paper>
      ))}
    </Container>
  );
}

const EXAMPLE = `config_id: my_connector
org_id: 1
transport: webhook
mode: dry_run
atom_type: discussion
event_kind: my_event
records_path: "$"
field_map:
  id: "$.id"
  payload.title: "$.title"
  payload.summary: "$.body"
  payload.actor: "$.user"
  payload.surface: "literal:my_app"
`;
