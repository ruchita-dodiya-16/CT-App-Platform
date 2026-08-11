import { describe, expect, it } from "vitest";

import { flagEnabledUnlessExplicitlyFalse } from "../runtime-env.js";

describe("flagEnabledUnlessExplicitlyFalse", () => {
  it("enables the flag when absent", () => {
    expect(flagEnabledUnlessExplicitlyFalse(undefined)).toBe(true);
  });

  it("enables the flag for undefined and null strings", () => {
    expect(flagEnabledUnlessExplicitlyFalse("undefined")).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse("null")).toBe(true);
  });

  it("enables the flag when set to true", () => {
    expect(flagEnabledUnlessExplicitlyFalse("true")).toBe(true);
  });

  it("disables the flag only when explicitly false", () => {
    expect(flagEnabledUnlessExplicitlyFalse("false")).toBe(false);
  });
});
