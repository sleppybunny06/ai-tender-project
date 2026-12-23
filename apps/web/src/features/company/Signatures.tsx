"use client";

import { useId, useRef, useState } from "react";
import { Button, Card, SectionTitle } from "@/components/ui";
import type { Director } from "@/features/annexures/types";
import { type ApiError, apiSend, apiUpload } from "@/lib/api";
import type { LibraryDocument } from "@/lib/types";
import { profileBody } from "./DirectorsExperience";
import { SignaturePad } from "./SignaturePad";
import { IMAGE_FILE, useFileUrl, useSignatureImages } from "./signatureImages";

type Slot =
  | { key: string; kind: "signatory"; name: string; role: string; doc: LibraryDocument | null }
  | { key: string; kind: "director"; name: string; role: string; doc: LibraryDocument | null; index: number }
  | { key: string; kind: "seal"; name: string; role: string; doc: LibraryDocument | null };

function Preview({ doc, name, seal }: { doc: LibraryDocument | null; name: string; seal?: boolean }) {
  const url = useFileUrl(doc?.stored_file_id);
  return (
    <div className="flex h-[84px] w-full items-center justify-center rounded-md bg-white px-3 shadow-[inset_0_0_0_1px_var(--color-line)] sm:w-[220px]">
      {doc && url ? (
        // eslint-disable-next-line @next/next/no-img-element -- a short-lived signed URL, not a static asset
        <img src={url} alt={seal ? "Company seal" : `Signature of ${name}`} className="max-h-[68px] max-w-full object-contain" />
      ) : doc ? (
        <span className="text-[12px] text-ink-3">Loading…</span>
      ) : (
        <span className="text-[12px] text-ink-3">{seal ? "No seal yet" : "No signature yet"}</span>
      )}
    </div>
  );
}

/**
 * Each person who signs bid documents keeps their signature here: drawn on the pad or uploaded as a photo or scan.
 * Documents print the signature of whoever signs them (the authorised signatory, or the director chosen on an
 * annexure) next to the company seal. A director without a signature here signs by hand: nobody else's is used.
 */
export function Signatures() {
  const { picked, profile, mutateLibrary, mutateProfile } = useSignatureImages();
  const [drawing, setDrawing] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const uploadFor = useRef<Slot | null>(null);
  const id = useId();

  if (!picked || !profile) return null;
  const directors = profile.directors ?? [];
  const slots: Slot[] = [
    {
      key: "signatory", kind: "signatory", name: profile.signatory_name || "Authorised signatory",
      role: profile.signatory_designation ? `${profile.signatory_designation}, authorised signatory` : "Authorised signatory (from the profile)",
      doc: picked.signatory,
    },
    ...directors.map((d, index): Slot => ({
      key: `director:${index}`, kind: "director", name: d.name, role: d.designation ? `${d.designation}, director` : "Director",
      doc: picked.director(d), index,
    })),
    { key: "seal", kind: "seal", name: "Company seal", role: "Stamped next to every signature", doc: picked.seal },
  ];

  async function run(key: string, fn: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await fn();
      await Promise.all([mutateLibrary(), mutateProfile()]);
      setDrawing(null);
    } catch (e) {
      setError((e as ApiError).detail ?? "That didn't work. Try again.");
    } finally {
      setBusy(null);
    }
  }

  const linkDirector = (index: number, docId: string | null) => {
    const next: Director[] = directors.map((d, i) => (i === index ? { ...d, signature_document_id: docId } : d));
    return apiSend("PUT", "company/profile", profileBody(profile, { directors: next }));
  };

  function store(slot: Slot, file: Blob, filename: string) {
    return run(slot.key, async () => {
      const form = new FormData();
      form.append("file", file, filename);
      form.append("doc_type", slot.kind === "seal" ? "Company seal" : "Signature");
      form.append("title", slot.kind === "seal" ? "Company seal" : `Signature of ${slot.name}`);
      const added = await apiUpload<LibraryDocument>("library", form);
      if (slot.kind === "director") await linkDirector(slot.index, added.id);
      // The old image goes: the newest is the one printed, and an old signature lying around is a risk.
      if (slot.doc && slot.doc.id !== added.id) await apiSend("DELETE", `library/${encodeURIComponent(slot.doc.id)}`);
    });
  }

  function remove(slot: Slot) {
    if (!slot.doc) return;
    if (!window.confirm(`Remove ${slot.kind === "seal" ? "the company seal" : `the signature of ${slot.name}`}? Documents will leave the space blank to sign by hand.`)) return;
    const doc = slot.doc;
    void run(slot.key, async () => {
      if (slot.kind === "director") await linkDirector(slot.index, null);
      await apiSend("DELETE", `library/${encodeURIComponent(doc.id)}`);
    });
  }

  function pickFile(slot: Slot) {
    uploadFor.current = slot;
    fileInput.current?.click();
  }

  function fileChosen(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    const slot = uploadFor.current;
    e.target.value = "";
    if (!file || !slot) return;
    if (!IMAGE_FILE.test(file.name)) {
      setError("Upload a PNG or JPG image. A PNG with a transparent background prints best.");
      return;
    }
    void store(slot, file, file.name);
  }

  return (
    <Card className="sm:p-7">
      <SectionTitle
        title="Signatures and seal"
        description="Sign once here, by drawing on the pad or uploading a scan. Every PDF and Word document prints the signature of the person who signs it, with the company seal. Without one, the space is left to sign by hand."
      />
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {error}
        </p>
      )}
      <input ref={fileInput} id={`${id}-file`} type="file" accept="image/png,image/jpeg" className="hidden" onChange={fileChosen} aria-label="Signature or seal image" />
      <ul className="mt-5 divide-y divide-line-soft border-y border-line-soft">
        {slots.map((slot) => (
          <li key={slot.key} className="py-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-[13.5px] font-medium text-ink">{slot.name}</p>
                <p className="text-[12.5px] text-ink-2">{slot.role}</p>
              </div>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Preview doc={slot.doc} name={slot.name} seal={slot.kind === "seal"} />
                <div className="flex flex-wrap gap-1.5 sm:flex-col">
                  {slot.kind !== "seal" && (
                    <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => setDrawing(slot.key)} aria-label={`Draw the signature of ${slot.name}`}>
                      {slot.doc ? "Sign again" : "Draw"}
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => pickFile(slot)} aria-label={`Upload ${slot.kind === "seal" ? "the company seal" : `the signature of ${slot.name}`}`}>
                    {busy === slot.key && drawing !== slot.key ? "Uploading…" : "Upload"}
                  </Button>
                  {slot.doc && (
                    <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => remove(slot)} aria-label={`Remove ${slot.kind === "seal" ? "the company seal" : `the signature of ${slot.name}`}`}>
                      Remove
                    </Button>
                  )}
                </div>
              </div>
            </div>
            {drawing === slot.key && (
              <div className="mt-3">
                <SignaturePad
                  label={`Signature pad for ${slot.name}`}
                  busy={busy === slot.key}
                  onCancel={() => setDrawing(null)}
                  onSave={(png) => void store(slot, png, "signature.png")}
                />
              </div>
            )}
          </li>
        ))}
      </ul>
      {directors.length === 0 && (
        <p className="mt-3 text-[12.5px] text-ink-3">Add directors under “Directors and past works” to keep their signatures too.</p>
      )}
    </Card>
  );
}
