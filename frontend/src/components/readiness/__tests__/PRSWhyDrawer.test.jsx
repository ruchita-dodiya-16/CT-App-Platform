import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import PRSWhyDrawer from "../PRSWhyDrawer";

describe("PRSWhyDrawer", () => {
  it("renders sanitized presentation content without internal identifiers", () => {
    const mockPresentation = {
      headline: "PRS ready (85/100)",
      score: 85,
      band: "ready",
      confidence: 0.9,
      gate_recommendation: "READY",
      top_drivers: ["High-quality test coverage is already present."],
      improvement_actions: ["Add a final reviewer sign-off before merge."],
      summary: "The evidence shows good test coverage.",
      gate_rationale: "Deterministic checks indicate the change can proceed.",
    };

    render(
      <PRSWhyDrawer
        open={true}
        onClose={() => {}}
        change={{ pr_number: 123, branch: "feature/prs" }}
        presentation={mockPresentation}
        loading={false}
      />
    );

    expect(screen.getByText("PR #123")).toBeDefined();
    expect(screen.getByText("The evidence shows good test coverage.")).toBeDefined();
    expect(screen.getByText("Deterministic checks indicate the change can proceed.")).toBeDefined();
    expect(screen.queryByText(/change_id/i)).toBeNull();
  });

  it("renders v2 presentation objects and evidence_summary_human", () => {
    const mockPresentation = {
      headline: "PRS warn (62/100)",
      gate_recommendation: "NEEDS_REVIEW",
      evidence_summary_human: "Evidence is incomplete for this change.",
      top_drivers: [{ code: "missing_ci", human_label: "CI evidence is missing.", severity: "high" }],
      improvement_actions: [{ code: "add_tests", human_label: "Add integration tests." }],
    };

    render(
      <PRSWhyDrawer
        open={true}
        onClose={() => {}}
        change={{ pr_number: 456 }}
        presentation={mockPresentation}
        loading={false}
      />
    );

    expect(screen.getByText("Evidence is incomplete for this change.")).toBeDefined();
    expect(screen.getByText("CI evidence is missing.")).toBeDefined();
    expect(screen.getByText("Add integration tests.")).toBeDefined();
  });
});
