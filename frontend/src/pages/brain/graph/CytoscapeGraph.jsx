import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Box, Button, Container, MenuItem, Stack, TextField, Typography } from "@mui/material";
import cytoscape from "cytoscape";

import { getChangeGraph, getGraphOverview, getProjectGraph, listChanges, listProjects } from "../brainClient.js";
import { useAuth } from "../../../auth/useAuth.js";

const COLOR_BY_TYPE = {
  change: "#1976d2",
  changeatom: "#1976d2",
  agent: "#6a1b9a",
  decision: "#7e57c2",
  threat: "#e53935",
  external_intel: "#ef6c00",
  policy: "#00897b",
  code: "#616161",
  function: "#9e9e9e",
  service: "#3949ab",
  person: "#ad1457",
  governance_trace: "#ffa000",
  verification: "#0288d1",
};

function formatErrorMessage(err) {
  const detail = err?.response?.data?.detail;
  const value = detail || err?.message || err;
  if (!value) return "Unknown error";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item === "string") return item;
        const loc = Array.isArray(item?.loc) ? item.loc.join(".") : item?.loc;
        return [loc, item?.msg].filter(Boolean).join(": ") || JSON.stringify(item);
      })
      .join("; ");
  }
  if (typeof value === "object") {
    const loc = Array.isArray(value.loc) ? value.loc.join(".") : value.loc;
    return [loc, value.msg || value.message || value.detail].filter(Boolean).join(": ") || JSON.stringify(value);
  }
  return String(value);
}

export default function CytoscapeGraph() {
  const ref = useRef(null);
  /** Cytoscape instance; kept in state so the data effect runs *after* the graph exists (refs alone race with useEffect). */
  const [cy, setCy] = useState(null);
  const { user } = useAuth();
  const orgId = user?.orgId ?? user?.org_id;
  const [projects, setProjects] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [changes, setChanges] = useState([]);
  const [selectedChangeId, setSelectedChangeId] = useState("");
  const [seed, setSeed] = useState("");
  const [loadError, setLoadError] = useState(null);
  const [graphMeta, setGraphMeta] = useState(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const instance = cytoscape({
      container: el,
      style: [
        {
          selector: "node",
          style: {
            "background-color": (n) => COLOR_BY_TYPE[n.data("type")] || "#888",
            label: "data(label)",
            "font-size": 10,
            color: "#000",
            "text-wrap": "wrap",
            "text-max-width": "100px",
          },
        },
        {
          selector: "edge",
          style: {
            "curve-style": "bezier",
            "target-arrow-shape": "triangle",
            "line-color": "#bbb",
            "target-arrow-color": "#bbb",
            label: "data(label)",
            "font-size": 8,
            color: "#666",
          },
        },
      ],
      layout: { name: "cose", animate: false, idealEdgeLength: 70 },
      elements: [],
    });
    setCy(instance);
    const observer = new ResizeObserver(() => {
      instance.resize();
      instance.fit(undefined, 48);
    });
    observer.observe(el);
    return () => {
      observer.disconnect();
      instance.destroy();
      setCy(null);
    };
  }, []);

  useEffect(() => {
    if (!orgId) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const [projectItems, changeData] = await Promise.all([
          listProjects(),
          listChanges({ orgId, limit: 25 }),
        ]);
        if (cancelled) return;
        const changeItems = changeData?.items || [];
        setProjects(projectItems);
        setChanges(changeItems);
      } catch (err) {
        console.error("brain graph options load failed", err);
        if (!cancelled) {
          setLoadError(formatErrorMessage(err));
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [orgId]);

  useEffect(() => {
    if (!cy || !orgId) return;
    let cancelled = false;
    setLoadError(null);
    (async () => {
      try {
        const data = seed
          ? await getChangeGraph(seed, orgId)
          : selectedChangeId
            ? await getChangeGraph(selectedChangeId, orgId)
            : selectedProjectId
              ? await getProjectGraph(selectedProjectId, { limit: 300 })
              : await getGraphOverview({ orgId });
        if (cancelled) return;
        const nodes = (data?.nodes || []).map((n) => ({
          data: {
            id: String(n.id),
            label: n.summary || n.label || n.id,
            type: (n.type || "").toLowerCase(),
          },
        }));
        const edges = (data?.edges || []).map((e, idx) => ({
          data: {
            id: `${e.src}-${e.dst}-${e.type}-${idx}`,
            source: String(e.src),
            target: String(e.dst),
            label: e.type,
          },
        }));
        cy.elements().remove();
        cy.add([...nodes, ...edges]);
        cy.resize();
        const layout = cy.layout({ name: "cose", animate: false });
        layout.run();
        cy.fit(undefined, 48);
        setGraphMeta({
          nodeCount: nodes.length,
          edgeCount: edges.length,
          project: data?.project,
          changeId: data?.change_id || selectedChangeId || seed,
        });
      } catch (err) {
        console.error("brain graph load failed", err);
        if (!cancelled) {
          setLoadError(formatErrorMessage(err));
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [cy, selectedProjectId, selectedChangeId, seed, orgId]);

  function loadSeed(id) {
    const nextSeed = id.trim();
    setSeed(nextSeed);
    if (nextSeed) {
      setSelectedChangeId("");
      setSelectedProjectId("");
    }
  }

  function fitGraph() {
    if (!cy) return;
    cy.resize();
    cy.fit(undefined, 48);
  }

  return (
    <Container maxWidth={false} sx={{ py: 2 }}>
      <Stack direction="row" spacing={2} sx={{ mb: 2 }} alignItems="flex-start">
        <Typography variant="h6" sx={{ flex: 1 }}>
          Graph explorer
        </Typography>
        <Button variant="outlined" size="small" onClick={fitGraph}>
          Fit graph
        </Button>
        <TextField
          select
          size="small"
          label="Recent change"
          value={selectedChangeId}
          onChange={(e) => {
            setSelectedChangeId(e.target.value);
            setSelectedProjectId("");
            setSeed("");
          }}
          sx={{ minWidth: 320 }}
        >
          <MenuItem value="">Org overview</MenuItem>
          {changes.map((change) => (
            <MenuItem key={change.change_id} value={String(change.change_id)}>
              {change.display_title || change.title || change.short_id || change.change_id}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          label="Project"
          value={selectedProjectId}
          onChange={(e) => {
            setSelectedProjectId(e.target.value);
            setSelectedChangeId("");
            setSeed("");
          }}
          sx={{ minWidth: 280 }}
        >
          <MenuItem value="">No project filter</MenuItem>
          {projects.map((project) => (
            <MenuItem key={project.id} value={String(project.id)}>
              {project.name || project.slug || `Project ${project.id}`}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          placeholder="optional change id drill-in"
          value={seed}
          onChange={(e) => setSeed(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && loadSeed(seed)}
          sx={{ minWidth: 320 }}
        />
      </Stack>
      {graphMeta ? (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          {graphMeta.project
            ? `${graphMeta.project.name || graphMeta.project.slug}: ${graphMeta.project.repo_count || 0} repos`
            : graphMeta.changeId
              ? `Change ${String(graphMeta.changeId).slice(-6)}`
              : "Org overview (recent changes)"}{" "}
          · {graphMeta.nodeCount} nodes · {graphMeta.edgeCount} edges
        </Typography>
      ) : null}
      {loadError ? (
        <Alert severity="error" sx={{ mb: 2 }}>
          Could not load graph: {loadError}
        </Alert>
      ) : null}
      <Box
        ref={ref}
        sx={{
          height: "calc(100vh - 200px)",
          border: "1px solid",
          borderColor: "divider",
          borderRadius: 1,
        }}
      />
    </Container>
  );
}
