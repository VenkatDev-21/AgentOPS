import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import {
  ChevronRight,
  Github,
  KeyRound,
  ScrollText,
  Settings2,
  ShieldCheck,
  Users,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { api } from '@/lib/api';
import { useAuth } from '@/app/AuthProvider';
import { Button, Card, CardHeader, ErrorNote, Field, Input, KeyValue, PageHeader, Tag } from '@/components/ui';

interface PasswordForm {
  current: string;
  next: string;
  confirm: string;
}

/**
 * Account settings for the signed-in person, plus the administrative surfaces.
 * Admin links are shortcuts only — the server enforces the same role gate on
 * each destination.
 */
export function SettingsPage() {
  const { user, can, updateSession } = useAuth();
  const [form, setForm] = useState<PasswordForm>({ current: '', next: '', confirm: '' });
  const [localError, setLocalError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const changePassword = useMutation({
    mutationFn: () => api.auth.changePassword(form.current, form.next),
    onSuccess: (result) => {
      // The backend revokes older tokens on password change and returns a fresh
      // one; persist it before clearing the form so the session stays valid.
      updateSession(result);
      setSuccess('Password updated.');
      setLocalError(null);
      setForm({ current: '', next: '', confirm: '' });
    },
  });

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSuccess(null);
    if (form.next.length < 10) {
      setLocalError('Use at least 10 characters for the new password.');
      return;
    }
    if (form.next !== form.confirm) {
      setLocalError('The new password and confirmation do not match.');
      return;
    }
    setLocalError(null);
    changePassword.mutate();
  };

  const adminLinks: { to: string; label: string; description: string; icon: LucideIcon }[] = [
    {
      to: '/users',
      label: 'Team & roles',
      description: 'Create accounts and assign Admin or Developer roles.',
      icon: Users,
    },
    {
      to: '/audit',
      label: 'Audit trail',
      description: 'Organization-wide audit events and model usage.',
      icon: ScrollText,
    },
    {
      to: '/code/settings',
      label: 'Deployment settings',
      description: 'Scanner registry, sandbox limits and integration status.',
      icon: Settings2,
    },
    {
      to: '/code/github',
      label: 'GitHub App',
      description: 'Installations, repository sync and connection tests.',
      icon: Github,
    },
  ];

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Settings"
        title="Settings"
        description="Your account, credentials and the administrative surfaces available to your role."
      />

      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader title="Profile" subtitle="Signed-in identity" />
          <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
            <KeyValue label="Full name">{user?.full_name ?? '—'}</KeyValue>
            <KeyValue label="Work email">{user?.email ?? '—'}</KeyValue>
            <KeyValue label="Roles">
              <span className="flex flex-wrap gap-1">
                {(user?.roles ?? []).map((role) => (
                  <Tag key={role}>{role === 'admin' ? 'Admin' : 'Developer'}</Tag>
                ))}
              </span>
            </KeyValue>
            <KeyValue label="Status">
              <span className="inline-flex items-center gap-1.5 text-success">
                <ShieldCheck className="h-3.5 w-3.5" />
                {user?.is_active ? 'Active' : 'Deactivated'}
              </span>
            </KeyValue>
          </dl>
        </Card>

        <Card>
          <CardHeader title="Change password" subtitle="Minimum 10 characters with a letter and a digit" />
          <form className="space-y-3 px-4 pb-4" onSubmit={onSubmit}>
            <Field label="Current password">
              <Input
                type="password"
                autoComplete="current-password"
                value={form.current}
                onChange={(event) => setForm({ ...form, current: event.target.value })}
                required
              />
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="New password">
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={form.next}
                  onChange={(event) => setForm({ ...form, next: event.target.value })}
                  required
                />
              </Field>
              <Field label="Confirm new password">
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={form.confirm}
                  onChange={(event) => setForm({ ...form, confirm: event.target.value })}
                  required
                />
              </Field>
            </div>
            <ErrorNote error={localError ?? changePassword.error} />
            {success ? (
              <p className="rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-sm text-success">
                {success}
              </p>
            ) : null}
            <div className="flex justify-end">
              <Button type="submit" loading={changePassword.isPending}>
                <KeyRound className="h-3.5 w-3.5" />
                Update password
              </Button>
            </div>
          </form>
        </Card>
      </div>

      {can('admin') ? (
        <div className="mt-4">
          <Card>
            <CardHeader
              title="Administration"
              subtitle="Restricted to administrators — the server enforces the same gate"
            />
            <ul className="divide-y divide-line/60">
              {adminLinks.map((item) => (
                <li key={item.to}>
                  <Link
                    to={item.to}
                    className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-elevated/40"
                  >
                    <item.icon className="h-4 w-4 shrink-0 text-primary" />
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium text-ink">{item.label}</span>
                      <span className="block text-xs text-muted">{item.description}</span>
                    </span>
                    <ChevronRight className="h-4 w-4 shrink-0 text-muted" />
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
