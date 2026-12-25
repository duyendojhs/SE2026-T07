import type { Metadata } from "next";
import "./globals.css";
import { RESTORE_SIDEBAR_SCRIPT } from "@/shared/components/layout/sidebarPreference";

export const dynamic = "force-dynamic";

const DESCRIPTION =
  "Metadata-only collaboration coach for student software teams.";

export const metadata: Metadata = {
  // The public address, so that previews never point at the server's own.
  metadataBase: new URL("https://ghcoach.duyendo.id.vn"),
  openGraph: {
    type: "website",
    siteName: "Project Coach",
    title: "GitHub Project Coach",
    description: DESCRIPTION,
  },
  twitter: { card: "summary_large_image" },
  title: {
    default: "GitHub Project Coach",
    template: "%s · GitHub Project Coach",
  },
  description: DESCRIPTION,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const runtimeApiOrigin = (
    process.env.API_ORIGIN ||
    process.env.NEXT_PUBLIC_API_ORIGIN ||
    ""
  ).trim();
  return (
    // The head script marks <html> before React takes over.
    <html lang="en" suppressHydrationWarning>
      <head>
        <meta name="gpc-api-origin" content={runtimeApiOrigin} />
        <script dangerouslySetInnerHTML={{ __html: RESTORE_SIDEBAR_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
