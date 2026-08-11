import React from "react";
import {
  Box,
  Card,
  CardContent,
  Chip,
  Grid,
  List,
  ListItem,
  ListItemText,
  Stack,
  Typography,
} from "@mui/material";

/**
 * Phase 2D readiness panels (plan §4.2 #5).
 *
 * Renders the 5 release-readiness panels described in the strategy doc:
 *
 *   - Operating window      → operating.time_windows
 *   - Customer impact rail  → business.customer_impacts + commitments
 *   - Commitment guardrail  → business.commitments
 *   - Performance delta     → operating.performance
 *   - Canary status         → operating.canaries
 *
 * Each panel hides gracefully when its backing slice is empty so a
 * change without performance signals doesn't render an empty card.
 */

function lst(bundle, slice, field) {
  const block = bundle?.[slice];
  if (!block) return [];
  const items = block[field];
  return Array.isArray(items) ? items : [];
}

function atomSummary(atom) {
  if (!atom) return "(no summary)";
  return (
    atom.summary ||
    atom.payload?.title ||
    atom.payload?.summary ||
    atom.atom_id ||
    "(no summary)"
  );
}

function StatusChip({ status }) {
  const map = {
    pass: "success",
    open: "success",
    healthy: "success",
    warn: "warning",
    pending: "warning",
    block: "error",
    closed: "error",
    failed: "error",
    breach: "error",
    regressed: "error",
  };
  if (!status) return null;
  const color = map[status.toLowerCase()] || "default";
  return <Chip size="small" color={color} label={status} />;
}

function PanelCard({ title, items, emptyHint, renderItem }) {
  if (!items.length) return null;
  return (
    <Card variant="outlined" sx={{ height: "100%" }}>
      <CardContent>
        <Typography variant="subtitle2" gutterBottom>
          {title}
        </Typography>
        <List dense disablePadding>
          {items.slice(0, 5).map((item, idx) => (
            <ListItem key={item.atom_id || idx} disableGutters alignItems="flex-start">
              {renderItem(item)}
            </ListItem>
          ))}
          {items.length > 5 && (
            <Typography variant="caption" color="text.secondary">
              … +{items.length - 5} more
            </Typography>
          )}
          {items.length === 0 && (
            <Typography variant="caption" color="text.secondary">
              {emptyHint}
            </Typography>
          )}
        </List>
      </CardContent>
    </Card>
  );
}

export default function ReadinessSlicePanels({ bundle }) {
  if (!bundle) return null;

  const timeWindows = lst(bundle, "operating", "time_windows");
  const customers = lst(bundle, "business", "customer_impacts");
  const commitments = lst(bundle, "business", "commitments");
  const performance = lst(bundle, "operating", "performance");
  const canaries = lst(bundle, "operating", "canaries");

  if (
    !timeWindows.length &&
    !customers.length &&
    !commitments.length &&
    !performance.length &&
    !canaries.length
  ) {
    return null;
  }

  return (
    <Box sx={{ mb: 2 }}>
      <Grid container spacing={2}>
        {!!timeWindows.length && (
          <Grid item xs={12} md={6} lg={4}>
            <PanelCard
              title="Operating window"
              items={timeWindows}
              emptyHint="No deploy windows defined."
              renderItem={(atom) => (
                <ListItemText
                  primary={atomSummary(atom)}
                  secondary={
                    <Stack direction="row" spacing={1} alignItems="center">
                      <StatusChip status={atom.payload?.status} />
                      {atom.payload?.next_open && (
                        <Typography variant="caption" color="text.secondary">
                          next open {atom.payload.next_open}
                        </Typography>
                      )}
                    </Stack>
                  }
                />
              )}
            />
          </Grid>
        )}
        {!!customers.length && (
          <Grid item xs={12} md={6} lg={4}>
            <PanelCard
              title="Customer impact rail"
              items={customers}
              emptyHint="No customer impacts identified."
              renderItem={(atom) => (
                <ListItemText
                  primary={atomSummary(atom)}
                  secondary={
                    <Stack direction="row" spacing={1} alignItems="center">
                      {atom.payload?.tier && (
                        <Chip size="small" label={`tier ${atom.payload.tier}`} />
                      )}
                      {atom.payload?.customer_id && (
                        <Typography variant="caption" color="text.secondary">
                          {atom.payload.customer_id}
                        </Typography>
                      )}
                    </Stack>
                  }
                />
              )}
            />
          </Grid>
        )}
        {!!commitments.length && (
          <Grid item xs={12} md={6} lg={4}>
            <PanelCard
              title="Commitment guardrail"
              items={commitments}
              emptyHint="No commitments at risk."
              renderItem={(atom) => (
                <ListItemText
                  primary={atomSummary(atom)}
                  secondary={
                    <Stack direction="row" spacing={1} alignItems="center">
                      <StatusChip status={atom.payload?.status} />
                      {atom.payload?.framework && (
                        <Chip
                          size="small"
                          variant="outlined"
                          label={atom.payload.framework}
                        />
                      )}
                    </Stack>
                  }
                />
              )}
            />
          </Grid>
        )}
        {!!performance.length && (
          <Grid item xs={12} md={6} lg={4}>
            <PanelCard
              title="Performance delta"
              items={performance}
              emptyHint="No performance probes recorded."
              renderItem={(atom) => {
                const delta =
                  atom.payload?.delta_pct ?? atom.payload?.regression_pct;
                return (
                  <ListItemText
                    primary={atomSummary(atom)}
                    secondary={
                      <Stack direction="row" spacing={1} alignItems="center">
                        {delta != null && (
                          <Chip
                            size="small"
                            color={delta >= 3 ? "warning" : "success"}
                            label={`Δ ${delta}%`}
                          />
                        )}
                        {atom.payload?.baseline_ms != null && (
                          <Typography variant="caption" color="text.secondary">
                            {atom.payload.baseline_ms}ms baseline
                          </Typography>
                        )}
                      </Stack>
                    }
                  />
                );
              }}
            />
          </Grid>
        )}
        {!!canaries.length && (
          <Grid item xs={12} md={6} lg={4}>
            <PanelCard
              title="Canary status"
              items={canaries}
              emptyHint="No canary runs."
              renderItem={(atom) => (
                <ListItemText
                  primary={atomSummary(atom)}
                  secondary={
                    <Stack direction="row" spacing={1} alignItems="center">
                      <StatusChip status={atom.payload?.status} />
                      {atom.payload?.cohort_size != null && (
                        <Typography variant="caption" color="text.secondary">
                          cohort {atom.payload.cohort_size}
                        </Typography>
                      )}
                    </Stack>
                  }
                />
              )}
            />
          </Grid>
        )}
      </Grid>
    </Box>
  );
}
