/** Full-page navigation (so the server layout re-reads the session cookie). Mocked in tests. */
export function goTo(url: string): void {
  window.location.assign(url);
}
