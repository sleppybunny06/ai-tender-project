import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { DEFAULT_PORTAL_DOMAINS } from "../src/config.js";
import { hostOf, isPortalDownload, normaliseDomain } from "../src/portals.js";

const portal = (item) => isPortalDownload(item, DEFAULT_PORTAL_DOMAINS);

describe("hostOf", () => {
  it("reads the host of http(s) and blob URLs, lower-cased", () => {
    assert.equal(hostOf("https://BidPlus.gem.gov.in/showbidDocument/1"), "bidplus.gem.gov.in");
    assert.equal(hostOf("blob:https://bidplus.gem.gov.in/2b0c-uuid"), "bidplus.gem.gov.in");
  });

  it("gives null for data, file and junk", () => {
    assert.equal(hostOf("data:application/pdf;base64,AAAA"), null);
    assert.equal(hostOf("file:///C:/x.pdf"), null);
    assert.equal(hostOf("not a url"), null);
    assert.equal(hostOf(""), null);
    assert.equal(hostOf(undefined), null);
  });
});

describe("isPortalDownload", () => {
  it("matches a GeM download", () => {
    assert.equal(portal({ url: "https://bidplus.gem.gov.in/showbidDocument/123" }), true);
  });

  it("does not match a look-alike host", () => {
    assert.equal(portal({ url: "https://evilgem.gov.in.example.com/x", referrer: "https://mail.example.com/" }), false);
    assert.equal(portal({ url: "https://notgem.gov.in/x" }), false);
  });

  it("matches on the referrer alone (NIC form posts)", () => {
    assert.equal(
      portal({ url: "https://files.example.net/download", referrer: "https://jharkhandtenders.gov.in/nicgep/app" }),
      true,
    );
  });

  it("matches a blob download created by a portal page", () => {
    assert.equal(portal({ url: "blob:https://bidplus.gem.gov.in/uuid" }), true);
  });

  it("matches on the final URL after redirects", () => {
    assert.equal(portal({ url: "https://short.example/x", finalUrl: "https://eprocure.gov.in/eprocure/app?x=1" }), true);
  });

  it("does not match a personal download", () => {
    assert.equal(portal({ url: "https://mail.google.com/attachment/1", referrer: "https://mail.google.com/" }), false);
  });
});

describe("normaliseDomain", () => {
  it("strips scheme, path, port and case", () => {
    assert.equal(normaliseDomain("https://Tenders.Example.gov.in/path?x=1"), "tenders.example.gov.in");
    assert.equal(normaliseDomain("  etenders.gov.in:443 "), "etenders.gov.in");
    assert.equal(normaliseDomain("*.gem.gov.in"), "gem.gov.in");
  });

  it("accepts localhost", () => {
    assert.equal(normaliseDomain("localhost"), "localhost");
    assert.equal(normaliseDomain("http://localhost:8765/"), "localhost");
  });

  it("rejects things that are not hostnames", () => {
    assert.equal(normaliseDomain("not a domain"), null);
    assert.equal(normaliseDomain(""), null);
    assert.equal(normaliseDomain("gov"), null);
  });
});
