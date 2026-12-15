import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { useNavigate } from 'react-router-dom';
import { Activity, ArrowRight, LockKeyhole, Mail, ShieldCheck, Sparkles } from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { Button, ErrorNote, Field, Input } from '@/components/ui';

interface LoginForm {
  email: string;
  password: string;
}

/*
 * Demo accounts are a local development affordance, never a shipped feature.
 * `import.meta.env.DEV` is inlined by Vite at build time, so a production build
 * folds this to `false` and the list below — passwords included — is dropped
 * from the bundle instead of merely hidden with CSS. A deliberate demo image
 * can opt back in with `VITE_DEMO_ACCOUNTS=true` (see frontend/.env.example).
 * The backend refuses to seed these accounts at all when APP_ENV=production.
 */
const DEMO_ACCOUNTS_ENABLED =
  import.meta.env.DEV || import.meta.env.VITE_DEMO_ACCOUNTS === 'true';

const DEMO_ACCOUNTS = [
  { role: 'Administrator', email: 'admin@agentops.dev', password: 'Admin@12345' },
  { role: 'Engineer', email: 'engineer@agentops.dev', password: 'Engineer@12345' },
  { role: 'Viewer', email: 'viewer@agentops.dev', password: 'Viewer@12345' },
];

export function LoginPage() {
  const { signIn, status } = useAuth();
  const navigate = useNavigate();
  const {
    register,
    handleSubmit,
    setValue,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginForm>({ defaultValues: { email: '', password: '' } });

  useEffect(() => {
    if (status === 'authenticated') navigate('/', { replace: true });
  }, [status, navigate]);

  const onSubmit = async (values: LoginForm) => {
    try {
      await signIn(values.email, values.password);
      navigate('/', { replace: true });
    } catch (error) {
      setError('root', {
        message: error instanceof Error ? error.message : 'Sign in failed. Please try again.',
      });
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-bg px-4 py-10">
      <div className="pointer-events-none absolute inset-0 grid-lines opacity-[0.35]" />

      <div className="relative grid w-full max-w-5xl gap-10 lg:grid-cols-[1.05fr_0.95fr]">
        <section className="hidden flex-col justify-center lg:flex">
          <div className="mb-6 flex items-center gap-3">
            <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-primary/15 text-primary">
              <Activity className="h-6 w-6" />
            </span>
            <div>
              <p className="text-base font-semibold tracking-tight text-ink">AgentOps Intelligence</p>
              <p className="text-[11px] uppercase tracking-[0.18em] text-muted">
                Autonomous incident response
              </p>
            </div>
          </div>

          <h1 className="text-balance text-3xl font-semibold leading-tight tracking-tight text-ink">
            Investigate faster.
            <br />
            Resolve smarter.
            <br />
            <span className="text-primary">Operate confidently.</span>
          </h1>
          <p className="mt-4 max-w-md text-sm leading-relaxed text-sub">
            Seven coordinated agents read your telemetry, build an evidence trail, propose a
            remediation plan and stop for human approval before anything is executed.
          </p>

          <ul className="mt-8 space-y-3 text-sm text-sub">
            {[
              ['Evidence-first investigations', 'Every claim links back to a log, alert or runbook passage.'],
              ['Human approval gate', 'Sensitive actions wait for an engineer — always.'],
              ['Simulated execution', 'Nothing touches production; verification is reproducible.'],
            ].map(([title, detail]) => (
              <li key={title} className="flex gap-3">
                <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                <span>
                  <span className="font-medium text-ink">{title}</span>
                  <span className="block text-xs text-muted">{detail}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="card p-6 sm:p-8">
          <div className="mb-6">
            <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-primary">
              Secure sign in
            </p>
            <h2 className="mt-1 text-xl font-semibold tracking-tight text-ink">Welcome back</h2>
            <p className="mt-1 text-sm text-sub">
              Use your workspace credentials. Roles are enforced by the API, not the browser.
            </p>
          </div>

          <form className="space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
            <Field label="Work email" error={errors.email?.message}>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
                <Input
                  className="pl-9"
                  type="email"
                  autoComplete="username"
                  placeholder="you@company.com"
                  {...register('email', { required: 'Enter your work email.' })}
                />
              </div>
            </Field>

            <Field label="Password" error={errors.password?.message}>
              <div className="relative">
                <LockKeyhole className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
                <Input
                  className="pl-9"
                  type="password"
                  autoComplete="current-password"
                  placeholder="••••••••"
                  {...register('password', { required: 'Enter your password.' })}
                />
              </div>
            </Field>

            <ErrorNote error={errors.root?.message} />

            <Button type="submit" className="w-full" loading={isSubmitting}>
              Sign in
              <ArrowRight className="h-4 w-4" />
            </Button>
          </form>

          {DEMO_ACCOUNTS_ENABLED ? (
            <div className="mt-6 border-t border-line pt-4">
              <p className="mb-2 flex items-center gap-1.5 text-[11px] uppercase tracking-[0.1em] text-muted">
                <ShieldCheck className="h-3.5 w-3.5" />
                Demo accounts
              </p>
              <div className="grid gap-1.5">
                {DEMO_ACCOUNTS.map((account) => (
                  <button
                    key={account.email}
                    type="button"
                    onClick={() => {
                      setValue('email', account.email);
                      setValue('password', account.password);
                    }}
                    className="flex items-center justify-between rounded-lg border border-line bg-bg/40 px-3 py-2 text-left transition-colors hover:border-primary/40 hover:bg-elevated/60"
                  >
                    <span>
                      <span className="block text-xs font-medium text-ink">{account.role}</span>
                      <span className="mono block text-[11px] text-muted">{account.email}</span>
                    </span>
                    <span className="text-[11px] text-primary">Use</span>
                  </button>
                ))}
              </div>
              <p className="mt-2 text-[11px] text-muted">
                Seeded for local development only — production accounts are created by an
                administrator.
              </p>
            </div>
          ) : (
            <p className="mt-6 flex items-start gap-1.5 border-t border-line pt-4 text-[11px] leading-relaxed text-muted">
              <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              Accounts are issued by your administrator. Demo credentials are never shipped in a
              production build.
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
