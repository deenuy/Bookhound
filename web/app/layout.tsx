import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Shell } from "@/components/Shell";
import { BEFORE_PAINT } from "@/prefs";
import "@fontsource-variable/google-sans-flex";
import "@fontsource-variable/literata";
import "./globals.css";
import "./notices.css";
import "./tokens.css";
import "./sidebar.css";

export const metadata: Metadata = { title: "Bookhound", description: "Finds the right page in your own books and papers" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: BEFORE_PAINT }} /></head>
      <body><Shell>{children}</Shell></body>
    </html>
  );
}
