import { vi } from "vitest";

/** One multipart request as the app handed it to fetch. Files appear as their names. */
export type SeenUpload = { url: string; csrf: string | null; contentType: string | null; fields: Record<string, string> };

/**
 * MSW 3 under jsdom never finishes reading a multipart request body (formData() and
 * arrayBuffer() hang; Blob bodies are fine), so upload tests record the FormData and headers
 * handed to fetch. The request still goes on through MSW, whose handler must not read the body.
 */
export function recordUploads(): SeenUpload[] {
  const seen: SeenUpload[] = [];
  const realFetch = globalThis.fetch;
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    if (init?.body instanceof FormData) {
      const headers = new Headers(init.headers);
      const fields: Record<string, string> = {};
      for (const [key, value] of init.body.entries()) {
        const text = value instanceof File ? value.name : value;
        fields[key] = key in fields ? `${fields[key]},${text}` : text;
      }
      seen.push({ url: String(input), csrf: headers.get("x-requested-with"), contentType: headers.get("content-type"), fields });
    }
    return realFetch(input, init);
  });
  return seen;
}
