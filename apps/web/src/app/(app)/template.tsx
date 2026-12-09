import { type ReactNode, ViewTransition } from "react";

// A template (unlike a layout) mounts afresh on every navigation, so React's <ViewTransition> sees
// the old page leave and the new one enter, and the browser animates between them (see
// globals.css, "Page transitions"). The sidebar and top bar have their own names, so they hold still.
export default function AppTemplate({ children }: { children: ReactNode }) {
  return (
    <ViewTransition enter="page-in" exit="page-out" update="page-in" default="none">
      <div>{children}</div>
    </ViewTransition>
  );
}
