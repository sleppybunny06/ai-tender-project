import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { steps } from "./fixtures";
import { StepTracker } from "./StepTracker";

describe("StepTracker", () => {
  it("shows the five steps in order with their states and the current step's message", () => {
    render(<StepTracker steps={steps({ match: "running", fill: "waiting", ready: "waiting" }, { identify: "Found 9 items.", match: "Matching…" })} />);
    const list = screen.getByRole("list", { name: "Progress" });
    const names = within(list).getAllByRole("listitem").map((li) => li.getAttribute("aria-label"));
    expect(names).toEqual(["Read: done", "Identified: done", "Matched: in progress", "Filled: waiting", "Ready: waiting"]);
    expect(screen.getByText("Matching…")).toBeInTheDocument();
    expect(screen.queryByText("Found 9 items.")).not.toBeInTheDocument();
  });

  it("puts a failed step's message forward", () => {
    render(<StepTracker steps={steps({ fill: "failed", ready: "waiting" }, { fill: "Fill failed: timeout" })} />);
    expect(screen.getByRole("listitem", { name: "Filled: failed" })).toBeInTheDocument();
    expect(screen.getByText("Fill failed: timeout")).toBeInTheDocument();
  });

  it("says when everything is ready", () => {
    render(<StepTracker steps={steps({}, { ready: "Word and PDF ready for review." })} />);
    expect(screen.getByText("Word and PDF ready for review.")).toBeInTheDocument();
  });

  it("shows a step waiting for the person to fill again", () => {
    render(<StepTracker steps={steps({ fill: "stale", ready: "waiting" }, { fill: "Changed — fill again" })} />);
    expect(screen.getByRole("listitem", { name: "Filled: changed, fill again" })).toBeInTheDocument();
    expect(screen.getByText("Changed — fill again")).toBeInTheDocument();
  });
});
