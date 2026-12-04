"use client";
import { useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Database,
  LayoutDashboard,
  MessageSquare,
  Radar,
  Search,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { OverviewTab } from "@/components/OverviewTab";
import { AgentChatTab } from "@/components/AgentChatTab";
import { ToolRegistryTab } from "@/components/ToolRegistryTab";
import { DiscoveryTab } from "@/components/DiscoveryTab";
import { ExecutionMonitorTab } from "@/components/ExecutionMonitorTab";
import { PayPalDataTab } from "@/components/PayPalDataTab";
import { RagTab } from "@/components/RagTab";
import { SystemSearchTab } from "@/components/SystemSearchTab";
import { EvaluationTab } from "@/components/EvaluationTab";

const NAV_GROUPS = [
  {
    group: "Workspace",
    items: [
      { id: "chat", label: "AI Agent Chat", icon: MessageSquare, badge: "Main" },
      { id: "overview", label: "Overview", icon: LayoutDashboard },
    ],
  },
  {
    group: "Orchestration & Tools",
    items: [
      { id: "registry", label: "Tool Registry", icon: Wrench },
      { id: "discovery", label: "Discovery Visualizer", icon: Radar },
      { id: "executions", label: "Execution Monitor", icon: Activity },
    ],
  },
  {
    group: "Data & Capabilities",
    items: [
      { id: "paypal", label: "PayPal Data Explorer", icon: Database },
      { id: "rag", label: "RAG Docs", icon: BookOpen },
      { id: "system", label: "System Search", icon: Search },
      { id: "evaluation", label: "Evaluation", icon: BarChart3 },
    ],
  },
] as const;

type TabId =
  | "chat"
  | "overview"
  | "registry"
  | "discovery"
  | "executions"
  | "paypal"
  | "rag"
  | "system"
  | "evaluation";

export default function HomePage() {
  const [active, setActive] = useState<TabId>("chat");

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#090d16] text-slate-100">
      {/* Left Sidebar */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-slate-800 bg-slate-950">
        <div className="border-b border-slate-800 px-5 py-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/40">
              <Radar className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">
                Agentic Orchestrator
              </h1>
              <p className="text-xs text-slate-400">
                Tool Orchestration Platform
              </p>
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-6 overflow-y-auto px-3.5 py-5">
          {NAV_GROUPS.map((grp) => (
            <div key={grp.group}>
              <div className="mb-2 px-3 text-xs font-semibold uppercase tracking-wider text-slate-500">
                {grp.group}
              </div>
              <div className="space-y-1">
                {grp.items.map((item) => {
                  const Icon = item.icon;
                  const isActive = active === item.id;
                  return (
                    <button
                      key={item.id}
                      onClick={() => setActive(item.id as TabId)}
                      className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-left text-sm font-medium transition ${
                        isActive
                          ? "bg-sky-600/20 text-sky-300 ring-1 ring-sky-500/40"
                          : "text-slate-300 hover:bg-slate-900 hover:text-white"
                      }`}
                    >
                      <span className="flex items-center gap-3">
                        <Icon className={`h-4 w-4 ${isActive ? "text-sky-400" : "text-slate-400"}`} />
                        {item.label}
                      </span>
                      {"badge" in item && item.badge && (
                        <span className="rounded-md bg-sky-500/20 px-2 py-0.5 text-xs font-semibold text-sky-300">
                          {item.badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-slate-800 p-4">
          <div className="flex items-center gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-3.5 py-2.5 text-emerald-300">
            <ShieldCheck className="h-5 w-5 shrink-0" />
            <div>
              <div className="text-sm font-semibold">Live-Money Disabled</div>
              <div className="text-xs text-emerald-400/80">
                LangGraph • Bifrost • RBAC
              </div>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <main className="flex-1 overflow-y-auto">
        {active === "chat" ? (
          <div className="h-full w-full">
            <AgentChatTab />
          </div>
        ) : (
          <div className="mx-auto max-w-7xl px-8 py-6">
            {active === "overview" && <OverviewTab />}
            {active === "registry" && <ToolRegistryTab />}
            {active === "discovery" && <DiscoveryTab />}
            {active === "executions" && <ExecutionMonitorTab />}
            {active === "paypal" && <PayPalDataTab />}
            {active === "rag" && <RagTab />}
            {active === "system" && <SystemSearchTab />}
            {active === "evaluation" && <EvaluationTab />}
          </div>
        )}
      </main>
    </div>
  );
}
