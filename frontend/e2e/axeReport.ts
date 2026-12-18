/**
 * Readable diagnostics for axe violations (Phase 6A closure). Formatting only:
 * which rules count as failures, and the assertion, stay in
 * expectAccessible (helpers.ts).
 *
 * Each offending element is named by its selector and HTML, with axe's own
 * failure summary; for color-contrast also the measured colours, ratio,
 * required ratio and font, so an intermittent contrast failure can be traced
 * to its element from the CI log alone.
 */
import type { Result } from "axe-core";

const HTML_MAX = 200;

type ContrastData = {
  fgColor?: string;
  bgColor?: string;
  contrastRatio?: number;
  expectedContrastRatio?: string;
  fontSize?: string;
  fontWeight?: string;
  messageKey?: string;
};

export type NodeReport = {
  target: string;
  html: string;
  summary: string;
  contrast?: ContrastData;
};

export type ViolationReport = {
  id: string;
  impact: string;
  help: string;
  nodes: NodeReport[];
};

function selector(target: unknown): string {
  // axe targets are selectors, or arrays of them through iframes / shadow roots.
  if (Array.isArray(target)) return target.map(selector).join(" >> ");
  return String(target);
}

function contrastOf(node: Result["nodes"][number]): ContrastData | undefined {
  for (const check of [...node.any, ...node.all, ...node.none]) {
    if (check.id === "color-contrast" || check.id === "color-contrast-enhanced") {
      const d = (check.data ?? {}) as ContrastData;
      return {
        ...(d.fgColor !== undefined && { fgColor: d.fgColor }),
        ...(d.bgColor !== undefined && { bgColor: d.bgColor }),
        ...(d.contrastRatio !== undefined && { contrastRatio: d.contrastRatio }),
        ...(d.expectedContrastRatio !== undefined && { expectedContrastRatio: d.expectedContrastRatio }),
        ...(d.fontSize !== undefined && { fontSize: d.fontSize }),
        ...(d.fontWeight !== undefined && { fontWeight: d.fontWeight }),
        ...(d.messageKey !== undefined && { messageKey: d.messageKey }),
      };
    }
  }
  return undefined;
}

export function reportViolations(violations: readonly Result[]): ViolationReport[] {
  return violations.map((v) => ({
    id: v.id,
    impact: v.impact ?? "unknown",
    help: v.help,
    nodes: v.nodes.map((n) => {
      const contrast = contrastOf(n);
      const html = n.html.length > HTML_MAX ? `${n.html.slice(0, HTML_MAX)}…` : n.html;
      return {
        target: selector(n.target),
        html,
        summary: (n.failureSummary ?? "").replace(/\s+/g, " ").trim(),
        ...(contrast && { contrast }),
      };
    }),
  }));
}

export function formatViolations(reports: readonly ViolationReport[]): string {
  const lines: string[] = [];
  for (const r of reports) {
    lines.push(`${r.id} (${r.impact}): ${r.help} — ${r.nodes.length} element(s)`);
    for (const n of r.nodes) {
      lines.push(`  • ${n.target}`);
      lines.push(`    html: ${n.html}`);
      if (n.contrast) {
        const c = n.contrast;
        lines.push(
          `    contrast: ${c.fgColor ?? "?"} on ${c.bgColor ?? "?"} = ${c.contrastRatio ?? "?"}:1` +
            ` (needs ${c.expectedContrastRatio ?? "?"}; ${c.fontSize ?? "?"}, ${c.fontWeight ?? "?"})` +
            (c.messageKey ? ` [${c.messageKey}]` : ""),
        );
      }
      if (n.summary) lines.push(`    ${n.summary}`);
    }
  }
  return lines.join("\n");
}
