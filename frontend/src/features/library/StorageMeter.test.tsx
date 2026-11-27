import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { usage } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { StorageMeter } from "./StorageMeter";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const serve = (u: ReturnType<typeof usage>) => server.use(http.get(backend("storage/usage"), () => HttpResponse.json(u)));

describe("StorageMeter", () => {
  it("storage_meter_levels", async () => {
    serve(usage(30.47));
    const { unmount } = renderWithSWR(<StorageMeter />);
    expect(await screen.findByText("Storage: 312 MB of 1 GB (30%)")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Storage used" })).toHaveAttribute("aria-valuenow", "30");
    expect(screen.queryByText("Storage is filling up")).not.toBeInTheDocument();
    unmount();

    serve(usage(75, "warn"));
    const warn = renderWithSWR(<StorageMeter />);
    expect(await screen.findByText("Storage is filling up")).toBeInTheDocument();
    warn.unmount();

    serve(usage(95, "critical"));
    renderWithSWR(<StorageMeter />);
    expect(await screen.findByText("Storage almost full: ask your admin to move old files to the archive.")).toBeInTheDocument();
    expect(screen.queryByText("Storage is filling up")).not.toBeInTheDocument();
  });
});
