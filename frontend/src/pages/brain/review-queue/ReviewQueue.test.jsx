import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import ReviewQueue from "./ReviewQueue.jsx";

const mockListReviewQueue = vi.fn();
const mockDecideReview = vi.fn();

vi.mock("../brainClient.js", () => ({
  listReviewQueue: (...args) => mockListReviewQueue(...args),
  decideReview: (...args) => mockDecideReview(...args),
}));

vi.mock("../../../auth/useAuth.js", () => ({
  useAuth: () => ({
    user: {
      org_id: 1,
      email: "reviewer@example.com",
    },
  }),
}));

beforeEach(() => {
  mockListReviewQueue.mockReset();
  mockDecideReview.mockReset();
});

describe("ReviewQueue", () => {
  it("renders a degraded backend response without crashing", async () => {
    mockListReviewQueue.mockResolvedValue({
      enabled: false,
      message: "Governance change view is not enabled for this environment.",
    });

    render(<ReviewQueue />);

    await waitFor(() => {
      expect(
        screen.getByText("Governance change view is not enabled for this environment."),
      ).toBeInTheDocument();
    });
    expect(screen.queryByText("Nothing in the queue. Confidence is high — congrats.")).not.toBeInTheDocument();
  });

  it("renders queue items from a normal backend response", async () => {
    mockListReviewQueue.mockResolvedValue({
      enabled: true,
      items: [
        {
          atom_id: "atom-1",
          atom_type: "ChangeAtom",
          confidence: 0.73,
          summary: "Needs review",
          change_id: "change-1",
        },
      ],
      count: 1,
    });

    render(<ReviewQueue />);

    await waitFor(() => {
      expect(screen.getByText("ChangeAtom (1)")).toBeInTheDocument();
    });
    expect(screen.getByText("atom-1")).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
  });
});
