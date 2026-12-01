// Response headers for every page (next.config.ts). Static files under /_next/static bypass Next on Cloudflare, so
// their headers come from public/_headers instead.
//
// Only frame-ancestors is set as a Content-Security-Policy: a full policy would need nonces for Next's inline
// scripts. Nothing embeds the app in a frame (the Chrome extension calls the backend directly).
export const SECURITY_HEADERS: { key: string; value: string }[] = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  // External links already use rel="noreferrer"; this covers everything else.
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
];
