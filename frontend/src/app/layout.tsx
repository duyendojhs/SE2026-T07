import type { Metadata } from "next";
import "./globals.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: {
    default: "GitHub Project Coach",
    template: "%s · GitHub Project Coach",
  },
  description: "Metadata-only collaboration coach for student software teams.",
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
    <html lang="en">
      <head>
        <meta name="gpc-api-origin" content={runtimeApiOrigin} />
      </head>
      <body>{children}</body>
    </html>
  );
}
