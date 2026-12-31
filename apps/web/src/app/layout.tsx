import type { Metadata } from "next";
import { StudioProvider } from "@/store/StudioProvider";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Higgs Studio — Local AI Video Production",
  description:
    "Consistent character, location, keyframe, and Wan 2.2 video storyboard studio.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="antialiased bg-obsidian-950 text-slate-100">
        <StudioProvider>
          <AppShell>{children}</AppShell>
        </StudioProvider>
      </body>
    </html>
  );
}
