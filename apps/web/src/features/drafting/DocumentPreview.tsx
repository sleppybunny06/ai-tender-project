"use client";

import { Fragment, type ReactNode } from "react";

/** One block of a draft's markup, parsed exactly as the backend does (apps/api/app/drafting/render.py, `parse`). */
export type DraftBlock =
  | { kind: "h1" | "h2" | "p"; text: string }
  | { kind: "table"; rows: string[][] }
  | { kind: "signature" | "turnover" };

const SEPARATOR = /^:?-{2,}:?$/;

export function parseDraft(body: string): DraftBlock[] {
  const blocks: DraftBlock[] = [];
  const paragraph: string[] = [];
  const table: string[][] = [];
  const flushParagraph = () => {
    if (paragraph.length) blocks.push({ kind: "p", text: paragraph.splice(0).join("\n") });
  };
  const flushTable = () => {
    if (table.length) blocks.push({ kind: "table", rows: table.splice(0) });
  };

  for (const raw of body.replace(/\r\n/g, "\n").split("\n")) {
    const stripped = raw.trim();
    if (stripped.length > 1 && stripped.startsWith("|") && stripped.endsWith("|")) {
      flushParagraph();
      const cells = stripped.slice(1, -1).split("|").map((c) => c.trim());
      if (!cells.every((c) => SEPARATOR.test(c))) table.push(cells);
      continue;
    }
    flushTable();
    if (!stripped) {
      flushParagraph();
    } else if (stripped === "[[signature]]" || stripped === "[[turnover_table]]") {
      flushParagraph();
      blocks.push({ kind: stripped === "[[signature]]" ? "signature" : "turnover" });
    } else if (stripped.startsWith("## ")) {
      flushParagraph();
      blocks.push({ kind: "h2", text: stripped.slice(3).trim() });
    } else if (stripped.startsWith("# ")) {
      flushParagraph();
      blocks.push({ kind: "h1", text: stripped.slice(2).trim() });
    } else {
      paragraph.push(stripped);
    }
  }
  flushParagraph();
  flushTable();
  return blocks;
}

/** Text with line breaks kept and blanks still to fill (runs of 4+ underscores) highlighted, as in the PDF. */
function Text({ text }: { text: string }) {
  const lines = text.split("\n");
  return (
    <>
      {lines.map((line, i) => (
        <Fragment key={i}>
          {i > 0 && <br />}
          {line.split(/(_{4,})/).map((part, j) =>
            /^_{4,}$/.test(part) ? (
              <mark key={j} className="doc-blank" title="To fill in">
                {part}
              </mark>
            ) : (
              <Fragment key={j}>{part}</Fragment>
            ),
          )}
        </Fragment>
      ))}
    </>
  );
}

function Table({ rows }: { rows: string[][] }) {
  const width = Math.max(...rows.map((r) => r.length));
  const pad = (r: string[]) => [...r, ...Array(width - r.length).fill("")];
  const [head, ...rest] = rows;
  const pairs = width === 2; // "particular | details" tables: the left column is the label
  return (
    <table className="doc-table my-[1.1em] w-full border-collapse">
      {pairs && <colgroup><col className="w-[38%]" /><col /></colgroup>}
      <thead>
        <tr>
          {pad(head).map((c, i) => (
            <th key={i} scope="col">
              <Text text={c} />
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rest.map((r, i) => (
          <tr key={i}>
            {pad(r).map((c, j) => (
              <td key={j} className={pairs && j === 0 ? "doc-label" : undefined}>
                <Text text={c} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Placeholder({ children }: { children: ReactNode }) {
  return <span className="doc-placeholder">{children}</span>;
}

/**
 * The draft laid out as an A4 page, the way the PDF will print it (styles: .doc-* in globals.css): letterhead band,
 * underlined centred title, justified paragraphs, ruled tables with a tinted header, and the signatory block. The
 * letterhead, the signatory's name and the signature and seal images come from the Library and profile when the PDF
 * is made, so they show here as placeholders. Turnover tables are filled from the profile in the PDF.
 */
export type PreviewImages = { letterhead?: string | null; signature?: string | null; seal?: string | null };

export function DocumentPreview({ body, title, images = {} }: { body: string; title?: string; images?: PreviewImages }) {
  const blocks = parseDraft(body);
  return (
    <div className="doc-desk">
      <article aria-label={title ? `Document: ${title}` : "Document"} className="doc-sheet">
        {images.letterhead ? (
          // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL
          <img src={images.letterhead} alt="Company letterhead" className="doc-letterhead-image" />
        ) : (
          <div className="doc-letterhead" aria-hidden>
            <span>Your letterhead from the Library prints here</span>
          </div>
        )}
        {blocks.length === 0 && <p className="doc-empty">This document is empty.</p>}
        {blocks.map((b, i) => {
          switch (b.kind) {
            case "h1":
              return (
                <h1 key={i} className="doc-title">
                  <Text text={b.text} />
                </h1>
              );
            case "h2":
              return (
                <h2 key={i} className="doc-heading">
                  <Text text={b.text} />
                </h2>
              );
            case "p":
              return (
                <p key={i} className="doc-para">
                  <Text text={b.text} />
                </p>
              );
            case "table":
              return <Table key={i} rows={b.rows} />;
            case "turnover":
              return (
                <Table
                  key={i}
                  rows={[
                    ["Financial year", "Turnover (Rs.)"],
                    ["", ""],
                    ["", ""],
                    ["", ""],
                  ]}
                />
              );
            case "signature":
              return (
                <div key={i} className="doc-signature">
                  <p className="font-bold">For the bidder</p>
                  <div className="doc-sign-space">
                    {images.signature ? (
                      // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL
                      <img src={images.signature} alt="Signature of the authorised signatory" className="doc-sign-image" />
                    ) : (
                      <span className="doc-sign-empty">Signs by hand</span>
                    )}
                    {images.seal ? (
                      // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL
                      <img src={images.seal} alt="Company seal" className="doc-seal-image" />
                    ) : (
                      <span className="doc-seal" aria-hidden>
                        Seal
                      </span>
                    )}
                  </div>
                  <p className="doc-small">(Signature of the authorised signatory with seal)</p>
                  <p>
                    <Placeholder>Name of the authorised signatory</Placeholder>
                  </p>
                  <p>
                    <Placeholder>Designation</Placeholder>
                  </p>
                  <p>Date: ____________</p>
                  <p>Place: ____________</p>
                </div>
              );
          }
        })}
      </article>
    </div>
  );
}
