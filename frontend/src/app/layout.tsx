import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "PartSync — Industrial Spare Parts Intelligence Network",
  description: "Shared industrial spare-parts discovery, normalization, and procurement network.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
