import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { SWRConfig } from "swr";

/** Render with a fresh SWR cache so tests don't share fetched data. `rerender` keeps the same cache. */
export function renderWithSWR(ui: ReactElement) {
  const cache = new Map();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <SWRConfig value={{ provider: () => cache, dedupingInterval: 0, shouldRetryOnError: false }}>{children}</SWRConfig>
  );
  return render(ui, { wrapper });
}

export const backend = (path: string) => `*/api/backend/${path}`;
