import useSWR from "swr";
import type { Director } from "@/features/annexures/types";
import { type ApiError, fetcher } from "@/lib/api";
import type { CompanyProfile, LibraryDocument } from "@/lib/types";

export const IMAGE_FILE = /\.(png|jpe?g)$/i;

type Profile = CompanyProfile & { directors?: Director[] };

const newest = (docs: LibraryDocument[]) => [...docs].sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;

/**
 * The images the backend prints on documents, chosen the same way (apps/api/app/drafting/routes.py, library_images):
 * the newest Letterhead and Company seal, each director's own signature, and for the profile signatory the newest
 * Signature image that is not a director's.
 */
export function pickSignatureImages(library: LibraryDocument[], directors: Director[]) {
  const images = library.filter((d) => IMAGE_FILE.test(d.filename));
  const byId = new Map(images.map((d) => [d.id, d]));
  const theirs = new Set(directors.map((d) => d.signature_document_id).filter((id): id is string => Boolean(id)));
  return {
    letterhead: newest(images.filter((d) => d.doc_type === "Letterhead")),
    seal: newest(images.filter((d) => d.doc_type === "Company seal")),
    signatory: newest(images.filter((d) => d.doc_type === "Signature" && !theirs.has(d.id))),
    director: (d: Director) => (d.signature_document_id ? byId.get(d.signature_document_id) ?? null : null),
  };
}

export function useSignatureImages() {
  const { data: library, mutate: mutateLibrary } = useSWR<LibraryDocument[], ApiError>("library", fetcher);
  const { data: profile, mutate: mutateProfile } = useSWR<Profile, ApiError>("company/profile", fetcher);
  const picked = library && profile ? pickSignatureImages(library, profile.directors ?? []) : null;
  return { picked, profile, library, mutateLibrary, mutateProfile };
}

/** A signed URL for a stored file, for showing an image (it expires, so SWR fetches a fresh one when needed). */
export function useFileUrl(storedFileId: string | null | undefined) {
  const { data } = useSWR<{ url: string }, ApiError>(storedFileId ? `files/${encodeURIComponent(storedFileId)}/url` : null, fetcher, {
    revalidateOnFocus: false,
    dedupingInterval: 5 * 60_000,
  });
  return data?.url ?? null;
}
