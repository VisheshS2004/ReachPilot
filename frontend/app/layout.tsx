// Root Next.js App Router layout mounting React Query providers, viewport, and global navigation.
import type { Metadata, Viewport } from "next";
import { Suspense } from "react";

import { ApiAuthGate } from "@/components/api-auth-gate";
import { Navbar } from "@/components/navbar";
import { Providers } from "@/components/providers";

import "./globals.css";

export const metadata: Metadata = {
  title: "Outreach Agent",
  description: "Personalized job outreach assistant with resume selection and human review.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col bg-slate-50 text-slate-900 overflow-x-hidden">
        <Providers>
          <Suspense fallback={<div className="h-14 border-b border-slate-200 bg-white" />}>
            <Navbar />
          </Suspense>
          <main className="mx-auto w-full max-w-6xl flex-1 px-3 py-4 sm:px-6 sm:py-8">
            {children}
          </main>
          <ApiAuthGate />
        </Providers>
      </body>
    </html>
  );
}
