import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import PRSOpenPRTable from "../PRSOpenPRTable";

describe("PRSOpenPRTable", () => {
  it("renders sanitized columns and values", () => {
    const items = [
      {
        change_ref: "opaque-ref",
        pr_number: 123,
        branch: "feature",
        change_score: 90,
        band: "ready",
        impact_weight: 1.0,
        projected_project_score: 85.0,
        gate_recommendation: "READY",
        top_drivers: ["CI evidence is missing for this change."],
        improvement_actions: [],
        change_status: "open",
        last_event_at: "2026-05-20T00:00:00Z",
      },
    ];

    render(<PRSOpenPRTable items={items} loading={false} onWhy={vi.fn()} />);

    expect(screen.getByText(/Pull Request/i)).toBeDefined();
    expect(screen.getByText(/Change PRS/i)).toBeDefined();
    expect(screen.getByText(/Impact/i)).toBeDefined();
    expect(screen.getByText(/Projected Project PRS/i)).toBeDefined();
    expect(screen.getByText(/Gate Recommendation/i)).toBeDefined();
    expect(screen.getByText(/Top Drivers/i)).toBeDefined();
    expect(screen.getByText(/What To Improve/i)).toBeDefined();
    expect(screen.getByText("PR #123")).toBeDefined();
    expect(screen.getByText("Ready")).toBeDefined();
    expect(screen.queryByText("ch_1")).toBeNull();
  });

  it("renders gate recommendation chips exactly as Ready | Needs Review | Not Ready", () => {
    const items = [
      {
        change_ref: "opaque-1",
        gate_recommendation: "READY",
        top_drivers: [],
        improvement_actions: [],
      },
      {
        change_ref: "opaque-2",
        gate_recommendation: "NEEDS_REVIEW",
        top_drivers: [],
        improvement_actions: [],
      },
      {
        change_ref: "opaque-3",
        gate_recommendation: "NOT_READY",
        top_drivers: [],
        improvement_actions: [],
      },
    ];

    render(<PRSOpenPRTable items={items} loading={false} onWhy={vi.fn()} />);

    expect(screen.getByText("Ready")).toBeDefined();
    expect(screen.getByText("Needs Review")).toBeDefined();
    expect(screen.getByText("Not Ready")).toBeDefined();
  });
});
