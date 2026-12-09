// Remembers the tender list the visitor last looked at (its filters and page), so "Tenders" in the
// breadcrumb and the back link return to that exact list instead of an unfiltered one.
const KEY = "td:last-tender-list";

export function rememberTenderList(qs: string): void {
  try {
    sessionStorage.setItem(KEY, qs ? `/tenders?${qs}` : "/tenders");
  } catch {
    // private mode or storage disabled: fall back to the plain list
  }
}

export function lastTenderList(): string {
  try {
    return sessionStorage.getItem(KEY) ?? "/tenders";
  } catch {
    return "/tenders";
  }
}
