import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Agentic Tool Orchestration Platform",
  description:
    "Hierarchical dynamic tool discovery, LangGraph orchestration, Bifrost LLM Gateway, PayPal integration, RAG & System Search.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}

