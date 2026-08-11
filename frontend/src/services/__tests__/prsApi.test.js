import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const buildApiUrl = vi.fn((path) => `http://example.test${path}`);

vi.mock("../api.js", () => ({
  buildApiUrl,
}));

import { prsApi } from "../prsApi.js";

function okResponse(body = {}) {
  return {
    ok: true,
    status: 200,
    json: vi.fn().mockResolvedValue(body),
  };
}

describe("prsApi", () => {
  beforeEach(() => {
    buildApiUrl.mockClear();
    localStorage.clear();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(okResponse({})));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses v2 project readiness routes", async () => {
    await prsApi.getProjectReadiness(10, "14d");
    await prsApi.getProjectTimeseries(10, {
      view: "day",
      from: "2026-04-02",
      to: "2026-05-28",
    });
    await prsApi.getProjectChanges(10, { status: "open", limit: 50 });

    expect(buildApiUrl).toHaveBeenNthCalledWith(1, "/v2/projects/10/readiness?window=14d");
    expect(buildApiUrl).toHaveBeenNthCalledWith(
      2,
      "/v2/projects/10/readiness/timeseries?view=day&from=2026-04-02&to=2026-05-28",
    );
    expect(buildApiUrl).toHaveBeenNthCalledWith(
      3,
      "/v2/projects/10/readiness/changes?status=open&limit=50",
    );
  });

  it("uses the v2 presentation endpoint", async () => {
    await prsApi.getPresentation({
      org_id: 1,
      project_id: "proj_1",
      change_id: "ch_1",
      target_surface: "ui",
    });

    expect(buildApiUrl).toHaveBeenCalledWith("/v2/prs/presentation");
    expect(fetch).toHaveBeenCalledWith(
      "http://example.test/v2/prs/presentation",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          org_id: 1,
          project_id: "proj_1",
          change_id: "ch_1",
          target_surface: "ui",
        }),
      }),
    );
  });
});
