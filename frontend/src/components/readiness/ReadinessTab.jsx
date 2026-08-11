import React, { useMemo, useState } from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { prsApi } from "../../services/prsApi.js";
import PRSOpenPRTable from "./PRSOpenPRTable.jsx";
import PRSProjectSummary from "./PRSProjectSummary.jsx";
import PRSSprintTrend from "./PRSSprintTrend.jsx";
import PRSWhyDrawer from "./PRSWhyDrawer.jsx";

const TREND_WEEKS = 8;

function defaultRange() {
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - TREND_WEEKS * 7);
  return {
    from: from.toISOString().slice(0, 10),
    to: to.toISOString().slice(0, 10),
  };
}

export default function ReadinessTab({ projectId, orgId }) {
  const range = useMemo(() => defaultRange(), []);
  const [selectedChange, setSelectedChange] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [presentation, setPresentation] = useState(null);
  const [presentationLoading, setPresentationLoading] = useState(false);

  // Include orgId in the deps so switching workspace clears the previous org's
  // scores and refetches against the new tenant; otherwise stale data renders
  // until the component unmounts.
  const summaryApi = useAPI(() => prsApi.getProjectReadiness(projectId), [projectId, orgId]);
  const trendApi = useAPI(
    () => prsApi.getProjectTimeseries(projectId, { view: "day", from: range.from, to: range.to }),
    [projectId, orgId, range.from, range.to],
  );
  const changesApi = useAPI(() => prsApi.getProjectChanges(projectId, { status: "open", limit: 50 }), [projectId, orgId]);

  async function openWhyDrawer(change) {
    setSelectedChange(change);
    setDrawerOpen(true);
    setPresentation(null);
    setPresentationLoading(true);
    try {
      const payload = await prsApi.getPresentation({
        org_id: orgId,
        project_id: String(projectId),
        change_id: change.change_id,
        target_surface: "ui",
      });
      setPresentation(payload);
    } finally {
      setPresentationLoading(false);
    }
  }

  // Surface API errors. A missing project readiness today returns 404 ("project
  // readiness not found") which is *expected* before any change has been
  // scored — distinguish it from a real fetch failure (500/401/network).
  const summaryError = summaryApi.error;
  const summaryIsMissing =
    summaryError && /not found|404/i.test(String(summaryError));
  const summaryIsFailure = summaryError && !summaryIsMissing;

  return (
    <div className="space-y-4">
      {summaryIsFailure ? (
        <div
          role="alert"
          className="rounded-md border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-300"
        >
          Failed to load project readiness: {String(summaryError)}
        </div>
      ) : null}
      {summaryIsMissing ? (
        <div
          role="status"
          className="rounded-md border border-border bg-surface p-3 text-sm text-text-3"
        >
          No readiness data for this project yet. Scores will appear after the
          first PR or commit event is processed.
        </div>
      ) : null}
      <PRSProjectSummary summary={summaryApi.data} />
      <PRSSprintTrend items={trendApi.data?.items || []} loading={trendApi.loading} />
      <div className="rounded-md border border-border bg-surface p-4">
        <div className="mb-3">
          <div className="text-sm font-semibold text-text">Open PR readiness</div>
          <div className="text-xs text-text-3">Current score, impact, projection, verdict, and next steps.</div>
        </div>
        {changesApi.error ? (
          <div
            role="alert"
            className="mb-2 rounded-md border border-red-500/40 bg-red-500/10 p-2 text-xs text-red-300"
          >
            Failed to load open PR readiness: {String(changesApi.error)}
          </div>
        ) : null}
        <PRSOpenPRTable items={changesApi.data?.items || []} loading={changesApi.loading} onWhy={openWhyDrawer} />
      </div>
      <PRSWhyDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        change={selectedChange}
        presentation={presentation}
        loading={presentationLoading}
      />
    </div>
  );
}
