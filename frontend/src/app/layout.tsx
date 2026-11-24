import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Tender Desk",
  description: "Government tenders for the team: find, shortlist and prepare bids.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">{children}</body>
    </html>
  );
}
