import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { FILE_ACCESS_HELP, readSavedFile, toFileUrl, uploadName } from "../src/files.js";

describe("toFileUrl", () => {
  it("converts a Windows path, escaping spaces and #", () => {
    assert.equal(toFileUrl("C:\\a b\\c#1.pdf"), "file:///C:/a%20b/c%231.pdf");
  });

  it("converts a POSIX path", () => {
    assert.equal(toFileUrl("/home/u/x.pdf"), "file:///home/u/x.pdf");
  });
});

describe("uploadName", () => {
  it("drops Chrome's duplicate-download suffix", () => {
    assert.equal(uploadName("C:\\Downloads\\Tendernotice_1 (1).pdf"), "Tendernotice_1.pdf");
    assert.equal(uploadName("/d/BOQ (12).xls"), "BOQ.xls");
  });

  it("keeps an ordinary name", () => {
    assert.equal(uploadName("/d/Annexure.pdf"), "Annexure.pdf");
    assert.equal(uploadName("C:\\Downloads\\F-2-51.pdf"), "F-2-51.pdf");
  });

  it("handles a name with no extension", () => {
    assert.equal(uploadName("/d/notice (3)"), "notice");
  });
});

describe("readSavedFile", () => {
  it("returns the file as a Blob", async () => {
    const fetchFn = async (url) => {
      assert.equal(url, "file:///C:/D/NIT.pdf");
      return new Response("%PDF-1.4 x", { status: 200 });
    };
    const blob = await readSavedFile("C:\\D\\NIT.pdf", fetchFn);
    assert.equal(await blob.text(), "%PDF-1.4 x");
  });

  it("explains file access when Chrome blocks the read", async () => {
    const fetchFn = async () => {
      throw new TypeError("Failed to fetch");
    };
    await assert.rejects(readSavedFile("C:\\D\\NIT.pdf", fetchFn), { message: FILE_ACCESS_HELP });
  });
});
