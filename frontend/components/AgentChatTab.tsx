"use client";
import { useRef, useState } from "react";

function renderFormattedText(text: string) {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="rounded bg-slate-800 px-1.5 py-0.5 text-sm text-sky-300">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}
import {
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Cpu,
  Plus,
  Send,
  ShieldAlert,
  Sparkles,
  User,
  Wrench,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

interface ChatResponse {
  conversation_id: string;
  trace_id: string;
  intent: string;
  selected_capability: string;
  selected_tools: Array<{
    tool_id: string;
    name: string;
    rerank_score?: number;
    executable?: boolean;
  }>;
  selected_tool_id: string | null;
  tool_arguments: Record<string, unknown>;
  validation_errors: string[];
  approval_status: string;
  execution_results: Record<string, unknown> | null;
  discovery_meta?: {
    total_indexed?: number;
    filtered_pool_size?: number;
    category_hint?: string | null;
  };
  model_metadata?: {
    classifier?: { via?: string; model?: string; usage?: { total_tokens?: number } };
    planner?: { via?: string; model?: string; usage?: { total_tokens?: number } };
  };
  latency_breakdown: Record<string, number>;
  response: string;
}

interface MessageTurn {
  id: string;
  role: "user" | "assistant";
  text: string;
  data?: ChatResponse;
  error?: string;
}

const SAMPLE_PROMPTS = [
  { label: "Create $50 Invoice", query: "Create and send an invoice for $50 to customer_123" },
  { label: "Sales Volume (Last Month)", query: "Calculate total sales volume for the previous month" },
  { label: "Open Disputes (user_123)", query: "Find open disputes associated with customer user_123" },
  { label: "Invoice Lifecycle (RAG)", query: "Explain the PayPal invoice lifecycle using documentation" },
  { label: "Failed Executions (System)", query: "Search execution history for failed PayPal operations" },
];

export function AgentChatTab() {
  const [query, setQuery] = useState("");
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const [turns, setTurns] = useState<MessageTurn[]>([]);
  const [loading, setLoading] = useState(false);
  const [expandedTurn, setExpandedTurn] = useState<Record<string, boolean>>({});
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const sendQuery = async (text: string, approved = false) => {
    const clean = text.trim();
    if (!clean || loading) return;

    if (!approved) {
      setTurns((prev) => [
        ...prev,
        { id: `u-${Date.now()}`, role: "user", text: clean },
      ]);
      setQuery("");
    }

    setLoading(true);
    try {
      const res = await apiFetch<ChatResponse>("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          user_query: clean,
          conversation_id: conversationId,
          approved,
        }),
      });
      setConversationId(res.conversation_id);
      const turnId = `a-${Date.now()}`;
      setTurns((prev) => [
        ...prev,
        { id: turnId, role: "assistant", text: res.response, data: res },
      ]);
      setExpandedTurn((prev) => ({ ...prev, [turnId]: true }));
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "assistant",
          text: "Request failed",
          error: err instanceof Error ? err.message : "Unknown error",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const resetChat = () => {
    setTurns([]);
    setConversationId(undefined);
    setQuery("");
  };

  return (
    <div className="flex h-full w-full flex-col bg-[#090d16]">
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-950/60 px-8 py-4">
        <div>
          <h2 className="flex items-center gap-2.5 text-xl font-semibold text-white">
            <Sparkles className="h-5 w-5 text-sky-400" />
            AI Agent Orchestrator
          </h2>
          <p className="mt-0.5 text-sm text-slate-400">
            Natural-language request → Dynamic Discovery (Top-K of 119 tools) → LangGraph → Bifrost → Guardrails & Execution
          </p>
        </div>
        <div className="flex items-center gap-3">
          {conversationId && (
            <span className="rounded-md bg-slate-900 px-3 py-1.5 font-mono text-xs text-slate-300 ring-1 ring-slate-800">
              {conversationId}
            </span>
          )}
          <button
            onClick={resetChat}
            className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-800"
          >
            <Plus className="h-4 w-4" />
            New Chat
          </button>
        </div>
      </div>

      {/* Full-Screen Scrollable Conversation Area */}
      <div className="flex-1 overflow-y-auto px-8 py-6">
        <div className="mx-auto flex h-full max-w-5xl flex-col space-y-5">
          {turns.length === 0 && (
            <div className="my-auto flex flex-col items-center justify-center py-10 text-center">
              <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
                <Bot className="h-7 w-7" />
              </div>
              <h3 className="text-2xl font-semibold text-white">
                How can I help you today?
              </h3>
              <p className="mt-2 max-w-2xl text-base text-slate-400">
                Ask to create PayPal invoices, inspect open disputes for{" "}
                <span className="font-mono text-sky-300">user_123</span>, run deterministic SQL sales analytics, or query documentation via RAG.
              </p>
              <div className="mt-7 grid w-full max-w-4xl grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {SAMPLE_PROMPTS.map((p) => (
                  <button
                    key={p.label}
                    onClick={() => sendQuery(p.query, false)}
                    className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-left transition hover:border-sky-500/60 hover:bg-slate-900"
                  >
                    <div className="text-sm font-semibold text-sky-300">{p.label}</div>
                    <div className="mt-1 text-xs leading-relaxed text-slate-400">{p.query}</div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((turn) => {
            if (turn.role === "user") {
              return (
                <div key={turn.id} className="flex justify-end">
                  <div className="flex max-w-3xl items-start gap-3 rounded-2xl rounded-tr-sm bg-sky-600/20 px-5 py-3.5 text-base text-white ring-1 ring-sky-500/40">
                    <div className="whitespace-pre-wrap leading-relaxed">{turn.text}</div>
                    <User className="mt-1 h-5 w-5 shrink-0 text-sky-300" />
                  </div>
                </div>
              );
            }

            const d = turn.data;
            const isExpanded = !!expandedTurn[turn.id];
            const totalMs = d
              ? Object.values(d.latency_breakdown || {}).reduce((a, b) => a + b, 0)
              : 0;
            const modelName =
              d?.model_metadata?.planner?.model ||
              d?.model_metadata?.classifier?.model ||
              "heuristic";

            return (
              <div key={turn.id} className="flex justify-start">
                <div className="w-full space-y-4 rounded-2xl rounded-tl-sm border border-slate-800 bg-slate-900/75 p-5">
                  {/* Assistant Header Badges */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="flex items-center gap-1.5 text-sm font-semibold text-sky-300">
                        <Bot className="h-4 w-4" /> Assistant
                      </span>
                      {d && (
                        <>
                          <span className="rounded-md bg-sky-950 px-2.5 py-1 font-medium text-sky-300 ring-1 ring-sky-500/30">
                            {d.intent}
                          </span>
                          <span className="rounded-md bg-indigo-950 px-2.5 py-1 font-medium text-indigo-300">
                            {d.selected_capability}
                          </span>
                          {d.selected_tool_id && (
                            <span className="flex items-center gap-1 rounded-md bg-slate-800 px-2.5 py-1 font-mono text-emerald-300">
                              <Wrench className="h-3.5 w-3.5" /> {d.selected_tool_id}
                            </span>
                          )}
                        </>
                      )}
                    </div>
                    {d && (
                      <div className="flex items-center gap-3 text-xs text-slate-400">
                        <span className="flex items-center gap-1">
                          <Cpu className="h-3.5 w-3.5" /> {modelName}
                        </span>
                        <span className="flex items-center gap-1">
                          <Clock className="h-3.5 w-3.5" /> {totalMs} ms
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Error State */}
                  {turn.error && (
                    <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3.5 text-sm text-rose-300">
                      {turn.error}
                    </div>
                  )}

                  {/* Approval Gate Banner */}
                  {d?.approval_status === "pending" && (
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/50 bg-amber-950/30 p-4">
                      <div className="flex items-center gap-2.5 text-sm text-amber-200">
                        <ShieldAlert className="h-5 w-5 shrink-0 text-amber-400" />
                        <span>
                          <strong>Human Approval Required:</strong> High-risk write{" "}
                          <span className="font-mono">{d.selected_tool_id}</span> with{" "}
                          <span className="font-mono">{JSON.stringify(d.tool_arguments)}</span>
                        </span>
                      </div>
                      <button
                        onClick={() =>
                          sendQuery(
                            turns.filter((t) => t.role === "user").slice(-1)[0]?.text || "",
                            true
                          )
                        }
                        disabled={loading}
                        className="flex items-center gap-2 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        Approve & Execute
                      </button>
                    </div>
                  )}

                  {/* Answer Text */}
                  <div className="whitespace-pre-wrap text-base leading-relaxed text-slate-100">
                    {renderFormattedText(turn.text)}
                  </div>

                  {/* Expandable Trace & Retrieval Inspector */}
                  {d && (
                    <div className="border-t border-slate-800 pt-3">
                      <button
                        onClick={() =>
                          setExpandedTurn((prev) => ({ ...prev, [turn.id]: !isExpanded }))
                        }
                        className="flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200"
                      >
                        {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                        Discovery Top-K ({d.selected_tools.length} of {d.discovery_meta?.total_indexed ?? 119}) & Execution Details
                      </button>

                      {isExpanded && (
                        <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2">
                          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                            <div className="mb-2 text-xs font-semibold uppercase text-slate-400">
                              Shortlisted Tools Bound to LLM
                            </div>
                            <div className="space-y-1.5">
                              {d.selected_tools.map((t) => (
                                <div
                                  key={t.tool_id}
                                  className={`flex items-center justify-between rounded-md px-3 py-1.5 text-xs ${
                                    t.tool_id === d.selected_tool_id
                                      ? "bg-sky-950/60 text-sky-200 ring-1 ring-sky-500/40"
                                      : "bg-slate-900/60 text-slate-300"
                                  }`}
                                >
                                  <span className="font-mono">{t.tool_id}</span>
                                  <span>{t.rerank_score ?? "-"}</span>
                                </div>
                              ))}
                            </div>
                          </div>

                          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                            <div className="mb-2 text-xs font-semibold uppercase text-slate-400">
                              Arguments, Latency & Output
                            </div>
                            <pre className="max-h-56 overflow-auto text-xs text-slate-300">
                              {JSON.stringify(
                                {
                                  trace_id: d.trace_id,
                                  tool_arguments: d.tool_arguments,
                                  latency_breakdown: d.latency_breakdown,
                                  execution_results: d.execution_results,
                                },
                                null,
                                2
                              )}
                            </pre>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          })}

          {loading && (
            <div className="flex items-center gap-2.5 text-sm text-sky-300">
              <Bot className="h-5 w-5 animate-pulse" />
              Running LangGraph (Classify → Discover Top-K → Plan → Guardrails → Execute)...
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Bottom Sticky Full-Width Composer */}
      <div className="border-t border-slate-800 bg-slate-950/80 px-8 py-4">
        <div className="mx-auto max-w-5xl">
          {turns.length > 0 && (
            <div className="mb-2.5 flex flex-wrap gap-2">
              {SAMPLE_PROMPTS.map((p) => (
                <button
                  key={p.label}
                  onClick={() => sendQuery(p.query, false)}
                  disabled={loading}
                  className="rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-xs text-slate-300 hover:border-sky-500 hover:text-white"
                >
                  {p.label}
                </button>
              ))}
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendQuery(query, false);
            }}
            className="flex gap-3"
          >
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask in natural language (e.g., Find open disputes for user_123, or Create a $50 invoice)..."
              className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-5 py-3.5 text-base text-white placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading || !query.trim()}
              className="flex items-center gap-2 rounded-xl bg-sky-600 px-6 py-3.5 text-base font-medium text-white transition hover:bg-sky-500 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              Send
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
