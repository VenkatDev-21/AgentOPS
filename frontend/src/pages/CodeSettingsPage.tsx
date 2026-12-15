import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Container, Cpu, Github, Settings2, TerminalSquare } from 'lucide-react';
import { api } from '@/lib/api';
import { formatBytes } from '@/lib/format';
import { CapabilityStrip } from '@/components/code';
import {
  Card,
  CardHeader,
  ErrorNote,
  KeyValue,
  PageHeader,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * Deployment settings (`/code/settings`, administrators only).
 *
 * This page reports the server's actual configuration. It does not edit
 * environment variables — changing them requires a restart, so the honest UI is
 * a read-only inventory plus the name of the variable to change.
 */
export function CodeSettingsPage() {
  const settings = useQuery({
    queryKey: ['code-settings'],
    queryFn: api.code.settings,
  });

  const data = settings.data;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Deployment settings"
        description="What the server is configured to do. Values come from environment variables and require a restart to change; nothing here writes configuration."
        actions={
          <Link to="/code/github" className="btn-ghost">
            <Github className="h-4 w-4" />
            GitHub connections
          </Link>
        }
      />

      <ErrorNote error={settings.error} />

      {settings.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading settings" />
        </div>
      ) : data ? (
        <>
          <CapabilityStrip capabilities={data.capabilities} />

          <div className="mb-4 grid gap-3 lg:grid-cols-3">
            <Card>
              <CardHeader
                title="Sandbox"
                action={
                  <StatusBadge
                    status={
                      !data.sandbox.execution_enabled
                        ? 'disabled'
                        : data.sandbox.available
                          ? 'available'
                          : 'unavailable'
                    }
                  />
                }
              />
              <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
                <KeyValue label="Execution enabled">{String(data.sandbox.execution_enabled)}</KeyValue>
                <KeyValue label="Runner available">{String(data.sandbox.available)}</KeyValue>
                <KeyValue label="Image">
                  <span className="mono text-xs">{data.sandbox.image || '—'}</span>
                </KeyValue>
                <KeyValue label="Timeout">{data.sandbox.timeout_seconds}s</KeyValue>
                <KeyValue label="Memory">{formatBytes(data.sandbox.memory_mb * 1024 * 1024)}</KeyValue>
                <KeyValue label="CPU">{data.sandbox.cpu_limit} core(s)</KeyValue>
                <KeyValue label="Network disabled">{String(data.sandbox.network_disabled)}</KeyValue>
              </dl>
              <p className="border-t border-line px-4 py-2 text-[11px] leading-snug text-muted">
                <Container className="mr-1 inline h-3 w-3" />
                Sandbox scans are blocked with <span className="mono">sandbox_not_configured</span>{' '}
                until a runner is provisioned. No scanner is simulated in its place.
              </p>
            </Card>

            <Card>
              <CardHeader title="Queue" action={<TerminalSquare className="h-4 w-4 text-muted" />} />
              <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
                <KeyValue label="Lease">{data.limits.scan_lease_seconds}s</KeyValue>
                <KeyValue label="Max attempts">{data.limits.scan_max_attempts}</KeyValue>
                <KeyValue label="Worker poll">{data.limits.worker_poll_seconds}s</KeyValue>
                <KeyValue label="Demo scans">{String(data.limits.demo_scans_enabled)}</KeyValue>
                <KeyValue label="Artifact dir">
                  <span className="mono text-xs">{data.limits.artifact_dir}</span>
                </KeyValue>
              </dl>
              <p className="border-t border-line px-4 py-2 text-[11px] leading-snug text-muted">
                <Cpu className="mr-1 inline h-3 w-3" />
                The worker claims jobs with a row lease and recovers expired leases on start.
              </p>
            </Card>

            <Card>
              <CardHeader
                title="GitHub App"
                action={<StatusBadge status={data.github.configured ? 'configured' : 'not_configured'} />}
              />
              <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
                <KeyValue label="Configured">{String(data.github.configured)}</KeyValue>
                <KeyValue label="Webhook path">
                  <span className="mono text-[11px]">{data.github.webhook_path}</span>
                </KeyValue>
              </dl>
              <div className="px-4 pb-4">
                <p className="mb-1 text-[11px] uppercase tracking-[0.08em] text-muted">
                  Missing settings
                </p>
                {data.github.missing_settings.length === 0 ? (
                  <p className="text-xs text-success">None.</p>
                ) : (
                  <ul className="space-y-1">
                    {data.github.missing_settings.map((item) => (
                      <li key={item} className="mono text-[11px] text-warning">
                        {item}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader
              title="Scanner registry"
              subtitle="Exactly what the worker can invoke. 'produces' states the output format, not a promise that results were obtained."
              action={<Settings2 className="h-4 w-4 text-muted" />}
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[940px] text-sm">
                <thead>
                  <tr className="border-y border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Scanner</th>
                    <th className="px-4 py-2 font-medium">Languages</th>
                    <th className="px-4 py-2 font-medium">Category</th>
                    <th className="px-4 py-2 font-medium">Command</th>
                    <th className="px-4 py-2 font-medium">Produces</th>
                    <th className="px-4 py-2 font-medium">Network</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {data.scanners.map((spec) => (
                    <tr key={spec.key} className="align-top hover:bg-elevated/40">
                      <td className="px-4 py-2">
                        <p className="text-xs font-medium text-ink">{spec.name}</p>
                        <p className="mono text-[11px] text-muted">{spec.key}</p>
                        {spec.notes ? (
                          <p className="mt-0.5 max-w-xs text-[11px] leading-snug text-muted">{spec.notes}</p>
                        ) : null}
                      </td>
                      <td className="px-4 py-2">
                        <div className="flex flex-wrap gap-1">
                          {spec.languages.map((language) => (
                            <Tag key={language}>{language}</Tag>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-2 text-xs text-sub">{spec.category}</td>
                      <td className="px-4 py-2">
                        <span className="mono text-[11px] text-sub">{spec.command.join(' ')}</span>
                        {spec.config_files.length > 0 ? (
                          <p className="mono text-[10px] text-muted">{spec.config_files.join(', ')}</p>
                        ) : null}
                      </td>
                      <td className="px-4 py-2 text-xs text-sub">{spec.produces}</td>
                      <td className="px-4 py-2 text-xs">
                        {spec.requires_network ? (
                          <span className="text-warning">required</span>
                        ) : (
                          <span className="text-muted">no</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card className="mt-3">
            <CardHeader title="Configuration variables" subtitle="Set on the server, then restart the API and worker" />
            <div className="grid gap-3 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-3">
              {[
                ['CODE_ARTIFACT_DIR', 'Where scanner artifacts are written'],
                ['CODE_SCAN_LEASE_SECONDS', 'Queue lease before a job is recoverable'],
                ['CODE_SCAN_MAX_ATTEMPTS', 'Attempts before a job is failed'],
                ['CODE_WORKER_POLL_SECONDS', 'Idle poll interval'],
                ['CODE_DEMO_SCANS_ENABLED', 'Allow replayed fixtures for demo repositories'],
                ['SANDBOX_EXECUTION_ENABLED', 'Permit sandbox execution'],
                ['SANDBOX_RUNNER_URL', 'Isolated runner endpoint; required to execute'],
                ['SANDBOX_IMAGE', 'Container image the runner executes'],
                ['SANDBOX_TIMEOUT_SECONDS', 'Hard limit per scanner'],
                ['GITHUB_APP_ID', 'GitHub App id (JWT issuer)'],
                ['GITHUB_APP_PRIVATE_KEY', 'PEM private key for the app JWT'],
                ['GITHUB_APP_SLUG', 'Slug used to build the install URL'],
                ['GITHUB_WEBHOOK_SECRET', 'HMAC secret verified on every delivery'],
              ].map(([name, description]) => (
                <div key={name} className="rounded-lg border border-line px-3 py-2">
                  <p className="mono text-[11px] text-ink">{name}</p>
                  <p className="mt-0.5 text-[11px] leading-snug text-muted">{description}</p>
                </div>
              ))}
            </div>
            <p className="border-t border-line px-4 py-2 text-[11px] text-muted">
              Full instructions: <span className="mono">docs/SCANNER_CONFIGURATION.md</span>,{' '}
              <span className="mono">docs/SANDBOX_SECURITY.md</span> and{' '}
              <span className="mono">docs/GITHUB_APP_SETUP.md</span>.
            </p>
          </Card>
        </>
      ) : null}
    </div>
  );
}
