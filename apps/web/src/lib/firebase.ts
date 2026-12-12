// Sign in with Google through Firebase, in the browser. Firebase is only the identity check: the
// ID token is exchanged once at /api/auth/google for the app's own session, then Firebase signs out.
// The web config is public by design (it names the project; it grants nothing on its own).

export type FirebaseWebConfig = { apiKey: string; authDomain: string; projectId: string; appId: string };

export function firebaseWebConfig(): FirebaseWebConfig | null {
  // Literal process.env.NEXT_PUBLIC_* reads: Next inlines them into the browser bundle at build time.
  const cfg = {
    apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY ?? "",
    authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN ?? "",
    projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID ?? "",
    appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID ?? "",
  };
  return Object.values(cfg).every((v) => v.trim()) ? cfg : null;
}

/** Google popup → Firebase ID token. Rejects with Error("cancelled") when the user closes the popup. */
export async function googleIdToken(): Promise<string> {
  const cfg = firebaseWebConfig();
  if (!cfg) throw new Error("Google sign-in is not set up");
  const [{ getApps, initializeApp }, { GoogleAuthProvider, getAuth, signInWithPopup, signOut }] = await Promise.all([
    import("firebase/app"),
    import("firebase/auth"),
  ]);
  const app = getApps()[0] ?? initializeApp(cfg);
  const auth = getAuth(app);
  try {
    const cred = await signInWithPopup(auth, new GoogleAuthProvider());
    return await cred.user.getIdToken();
  } catch (err) {
    const code = (err as { code?: string }).code ?? "";
    if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request" || code === "auth/user-cancelled") {
      throw new Error("cancelled");
    }
    throw err;
  } finally {
    await signOut(auth).catch(() => undefined);
  }
}
