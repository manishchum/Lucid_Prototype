'use client';

import React, { useEffect, useRef } from 'react';
import { AlertTriangle, Bot, User } from 'lucide-react';
import type { FailureFinding, TranscriptTurn } from '@/lib/voice/evaluations-api';
import { parseTurnNumbers, SeverityBadge } from './eval-ui-helpers';

interface TranscriptViewerProps {
  turns: TranscriptTurn[];
  findings: FailureFinding[];
  highlightedTurn?: number | null;
}

export function TranscriptViewer({ turns, findings, highlightedTurn }: TranscriptViewerProps) {
  const turnRefs = useRef<Record<number, HTMLDivElement | null>>({});

  useEffect(() => {
    if (highlightedTurn && turnRefs.current[highlightedTurn]) {
      turnRefs.current[highlightedTurn]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [highlightedTurn]);

  const findingsByTurn = React.useMemo(() => {
    const map = new Map<number, FailureFinding[]>();
    for (const f of findings) {
      for (const num of parseTurnNumbers(f.turn_reference)) {
        const list = map.get(num) || [];
        list.push(f);
        map.set(num, list);
      }
    }
    return map;
  }, [findings]);

  if (!turns || turns.length === 0) {
    return (
      <div className="p-6 text-center text-sm text-slate-500 border border-slate-200 rounded-lg bg-slate-50/50">
        No sanitized transcript turns are available for this interaction.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-xs text-slate-500 px-1">
        <span>{turns.length} sanitized turns (read-only)</span>
        <span>PII scrubbed before evaluation</span>
      </div>

      <div className="space-y-2.5">
        {turns.map((turn) => {
          const isAgent = turn.role === 'assistant';
          const turnFindings = findingsByTurn.get(turn.turn_id) || [];
          const isProblematic = turnFindings.length > 0;
          const isFocused = highlightedTurn === turn.turn_id;

          return (
            <div
              key={`${turn.turn_id}-${turn.role}`}
              ref={(el) => {
                turnRefs.current[turn.turn_id] = el;
              }}
              className={`rounded-lg border p-3 transition-colors ${
                isFocused
                  ? 'border-[#2563EB] bg-blue-50/40 ring-1 ring-[#2563EB]'
                  : isProblematic
                  ? 'border-red-200 bg-red-50/30'
                  : isAgent
                  ? 'border-slate-200 bg-white'
                  : 'border-slate-200 bg-slate-50/60'
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-700">
                    {isAgent ? (
                      <Bot className="w-3.5 h-3.5 text-[#2563EB]" />
                    ) : (
                      <User className="w-3.5 h-3.5 text-slate-500" />
                    )}
                    {isAgent ? 'Agent' : 'Candidate'}
                  </span>
                  <span className="text-[11px] font-mono text-slate-400">Turn {turn.turn_id}</span>
                  {turn.language_name && (
                    <span className="text-[11px] text-slate-400">· {turn.language_name}</span>
                  )}
                </div>
                {turn.timestamp && (
                  <span className="text-[11px] text-slate-400">{turn.timestamp}</span>
                )}
              </div>

              <p className="text-sm text-slate-800 whitespace-pre-wrap leading-relaxed">
                {turn.content}
              </p>

              {turnFindings.length > 0 && (
                <div className="mt-2.5 pt-2 border-t border-red-200/70 space-y-1.5">
                  {turnFindings.map((f) => (
                    <div
                      key={f.finding_id}
                      className="flex items-start gap-2 text-xs text-red-800 bg-white/80 border border-red-200 rounded px-2.5 py-1.5"
                    >
                      <AlertTriangle className="w-3.5 h-3.5 text-red-600 shrink-0 mt-0.5" />
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <SeverityBadge severity={f.severity} />
                          <span className="font-medium">{f.failure_subcategory.replace(/_/g, ' ')}</span>
                        </div>
                        <p className="text-slate-700">{f.description}</p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
