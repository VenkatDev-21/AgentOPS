import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AnalysisModeBadge, CapabilityStrip, DiffViewer, SeverityBars } from '@/components/code';
import type { CodeCapabilities } from '@/lib/codeTypes';

const DEGRADED: CodeCapabilities = {
  sandbox_execution: false,
  sandbox_reason: 'No sandbox runner is configured for this deployment.',
  demo_scans: true,
  github_configured: false,
  github_missing_settings: ['GITHUB_APP_ID', 'GITHUB_APP_PRIVATE_KEY'],
  ai_investigation: false,
  ai_provider: 'deterministic',
  ai_note: 'Investigations summarize evidence without a language model.',
  pull_requests: false,
  pull_request_reason: 'GitHub App credentials are missing.',
};

const FULL: CodeCapabilities = {
  ...DEGRADED,
  sandbox_execution: true,
  github_configured: true,
  ai_investigation: true,
  ai_provider: 'gemini',
};

describe('CapabilityStrip', () => {
  it('states plainly when the sandbox is missing', () => {
    render(<CapabilityStrip capabilities={DEGRADED} />);
    expect(screen.getByText('Sandbox not provisioned')).toBeInTheDocument();
    expect(screen.getByText(/GITHUB_APP_ID/)).toBeInTheDocument();
    expect(screen.getByText('Deterministic investigations only')).toBeInTheDocument();
  });

  it('reports confirmed capabilities without exaggerating', () => {
    render(<CapabilityStrip capabilities={FULL} />);
    expect(screen.getByText('Sandbox execution')).toBeInTheDocument();
    expect(screen.getByText('GitHub App connected')).toBeInTheDocument();
    expect(screen.getByText('AI investigations via gemini')).toBeInTheDocument();
  });

  it('renders nothing without data rather than guessing', () => {
    const { container } = render(<CapabilityStrip />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('AnalysisModeBadge', () => {
  it('labels a live Gemini run as live Gemini analysis', () => {
    render(
      <AnalysisModeBadge
        analysisMode="live_ai"
        provider="gemini"
        model="gemini-2.0-flash"
        aiGenerated
      />,
    );
    expect(screen.getByText('Live Gemini analysis')).toBeInTheDocument();
  });

  it('labels a deterministic run as deterministic with no LLM call', () => {
    render(
      <AnalysisModeBadge analysisMode="deterministic" provider="mock" aiGenerated={false} />,
    );
    expect(screen.getByText('Deterministic analysis')).toBeInTheDocument();
    expect(screen.getByText(/mock provider — no LLM call/)).toBeInTheDocument();
  });
});

describe('SeverityBars', () => {
  it('shows the legend for the counts it was given', () => {
    render(<SeverityBars counts={{ critical: 2, high: 3, low: 1 }} />);
    expect(screen.getByText('critical · 2')).toBeInTheDocument();
    expect(screen.getByText('high · 3')).toBeInTheDocument();
    expect(screen.getByText('low · 1')).toBeInTheDocument();
    expect(screen.queryByText(/medium/)).not.toBeInTheDocument();
  });

  it('stays quiet when there is nothing to report', () => {
    render(<SeverityBars counts={{}} />);
    expect(screen.getByText('No findings recorded.')).toBeInTheDocument();
  });
});

describe('DiffViewer', () => {
  const diff = [
    'diff --git a/app/payments/charge.py b/app/payments/charge.py',
    '--- a/app/payments/charge.py',
    '+++ b/app/payments/charge.py',
    '@@ -1,2 +1,2 @@',
    '-import typing',
    '+from typing import Any',
    ' x = 1',
  ].join('\n');

  it('colours additions and deletions without executing anything', () => {
    const { container } = render(<DiffViewer diff={diff} />);
    expect(screen.getByText('+from typing import Any')).toHaveClass('bg-success/10');
    expect(screen.getByText('-import typing')).toHaveClass('bg-critical/10');
    expect(screen.getByText('@@ -1,2 +1,2 @@')).toHaveClass('text-primary');
    // The unchanged context line carries no diff colouring.
    const lines = container.querySelectorAll('.whitespace-pre');
    expect(lines[lines.length - 1].textContent).toBe(' x = 1');
    expect(lines[lines.length - 1]).toHaveClass('text-sub');
  });

  it('renders every line exactly once', () => {
    const { container } = render(<DiffViewer diff={diff} />);
    expect(container.querySelectorAll('.whitespace-pre')).toHaveLength(diff.split('\n').length);
  });
});
