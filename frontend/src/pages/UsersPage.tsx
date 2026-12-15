import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRound, Search, ShieldCheck, UserPlus, Users } from 'lucide-react';
import { api } from '@/lib/api';
import type { UserSummary } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import { formatDateTime, relativeTime } from '@/lib/format';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Modal,
  PageHeader,
  Select,
  Spinner,
  Tag,
} from '@/components/ui';

interface CreateUserForm {
  full_name: string;
  email: string;
  password: string;
  role: 'admin' | 'engineer' | 'viewer';
}

const ROLES: { id: CreateUserForm['role']; title: string; summary: string }[] = [
  {
    id: 'admin',
    title: 'Administrator',
    summary: 'Everything an engineer can do, plus creating accounts, changing roles and reading the audit trail.',
  },
  {
    id: 'engineer',
    title: 'Engineer',
    summary: 'Declare incidents, upload logs, run investigations, execute remediation and resolve incidents.',
  },
  {
    id: 'viewer',
    title: 'Viewer',
    summary: 'Read-only: dashboards, incidents, investigations, reports. Every write is refused with 403.',
  },
];

export function UsersPage() {
  const { user: me } = useAuth();
  const queryClient = useQueryClient();
  const [q, setQ] = useState('');
  const [role, setRole] = useState('');
  const [createOpen, setCreateOpen] = useState(false);

  const form = useForm<CreateUserForm>({
    defaultValues: { full_name: '', email: '', password: '', role: 'engineer' },
  });

  const users = useQuery({
    queryKey: ['users', q, role],
    queryFn: () =>
      api.users.list({ q: q.trim() || undefined, role: role || undefined, page_size: 100 }),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['users'] });
    void queryClient.invalidateQueries({ queryKey: ['users', 'assignable'] });
  };

  const createUser = useMutation({
    mutationFn: (values: CreateUserForm) =>
      api.users.create({
        full_name: values.full_name.trim(),
        email: values.email.trim().toLowerCase(),
        password: values.password,
        role: values.role,
      }),
    onSuccess: () => {
      invalidate();
      setCreateOpen(false);
      form.reset();
    },
  });

  const changeRole = useMutation({
    mutationFn: ({ id, next }: { id: string; next: string }) => api.users.updateRole(id, next),
    onSuccess: invalidate,
  });

  const toggleActive = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => api.users.setActive(id, active),
    onSuccess: invalidate,
  });

  const onSubmit = form.handleSubmit((values) => createUser.mutate(values));
  const rows = users.data?.items ?? [];

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Access control"
        title="People & roles"
        description="Accounts are created by an administrator and the role decides what the server allows. There is no self-service sign-up in the product: the three demo logins come from the seed script."
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <UserPlus className="h-3.5 w-3.5" />
            Add teammate
          </Button>
        }
      />

      <div className="mb-4 grid gap-3 md:grid-cols-3">
        {ROLES.map((item) => (
          <Card key={item.id} className="p-4">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
                {item.id === 'admin' ? (
                  <ShieldCheck className="h-4 w-4" />
                ) : item.id === 'engineer' ? (
                  <KeyRound className="h-4 w-4" />
                ) : (
                  <Users className="h-4 w-4" />
                )}
              </span>
              <p className="text-sm font-medium text-ink">{item.title}</p>
              <Tag>{item.id}</Tag>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-muted">{item.summary}</p>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader
          title="Accounts"
          subtitle={`${users.data?.total ?? 0} account(s) in this organization`}
          action={
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <Input
                  className="!w-56 !pl-8"
                  placeholder="Search name or email"
                  value={q}
                  onChange={(event) => setQ(event.target.value)}
                />
              </div>
              <Select className="!w-36" value={role} onChange={(event) => setRole(event.target.value)}>
                <option value="">All roles</option>
                <option value="admin">Admin</option>
                <option value="engineer">Engineer</option>
                <option value="viewer">Viewer</option>
              </Select>
            </div>
          }
        />

        {users.isLoading ? (
          <div className="px-4 py-6">
            <Spinner label="Loading accounts" />
          </div>
        ) : users.isError ? (
          <div className="px-4 py-4">
            <ErrorNote error={users.error} />
          </div>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<Users className="h-6 w-6" />}
            title="No accounts match"
            description="Clear the filters or add a teammate account."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-y border-line text-[11px] uppercase tracking-[0.08em] text-muted">
                  <th className="px-4 py-2 font-medium">Person</th>
                  <th className="px-4 py-2 font-medium">Role</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Last sign-in</th>
                  <th className="px-4 py-2 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row: UserSummary) => {
                  const isMe = row.id === me?.id;
                  const busy = changeRole.isPending || toggleActive.isPending;
                  return (
                    <tr key={row.id} className="border-b border-line/60 last:border-0">
                      <td className="px-4 py-3">
                        <p className="font-medium text-ink">
                          {row.full_name}
                          {isMe ? <span className="ml-2 text-[11px] text-muted">(you)</span> : null}
                        </p>
                        <p className="text-xs text-muted">{row.email}</p>
                      </td>
                      <td className="px-4 py-3">
                        <Select
                          className="!w-32"
                          value={row.roles[0]}
                          disabled={isMe || changeRole.isPending}
                          onChange={(event) =>
                            changeRole.mutate({ id: row.id, next: event.target.value })
                          }
                        >
                          <option value="admin">Admin</option>
                          <option value="engineer">Engineer</option>
                          <option value="viewer">Viewer</option>
                        </Select>
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={
                            row.is_active
                              ? 'chip border-success/30 bg-success/10 text-success'
                              : 'chip border-line bg-elevated text-muted'
                          }
                        >
                          {row.is_active ? 'active' : 'deactivated'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-sub">
                        <span title={formatDateTime(row.last_login_at)}>
                          {row.last_login_at ? relativeTime(row.last_login_at) : 'never'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          variant={row.is_active ? 'ghost' : 'subtle'}
                          disabled={isMe || busy}
                          onClick={() => toggleActive.mutate({ id: row.id, active: !row.is_active })}
                        >
                          {row.is_active ? 'Deactivate' : 'Activate'}
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {changeRole.error ? (
          <div className="px-4 pb-4">
            <ErrorNote error={changeRole.error} />
          </div>
        ) : null}
        {toggleActive.error ? (
          <div className="px-4 pb-4">
            <ErrorNote error={toggleActive.error} />
          </div>
        ) : null}
      </Card>

      <Modal
        open={createOpen}
        onClose={() => {
          setCreateOpen(false);
          form.reset();
        }}
        title="Add teammate"
        description="Administrators create the account; the person signs in with the password you set here."
        width="max-w-xl"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => {
                setCreateOpen(false);
                form.reset();
              }}
            >
              Cancel
            </Button>
            <Button onClick={onSubmit} loading={createUser.isPending}>
              Create account
            </Button>
          </>
        }
      >
        <form className="grid gap-3" onSubmit={onSubmit}>
          <Field label="Full name" error={form.formState.errors.full_name?.message}>
            <Input
              placeholder="Ravi Kumar"
              {...form.register('full_name', {
                required: 'Full name is required.',
                minLength: { value: 2, message: 'Enter at least 2 characters.' },
              })}
            />
          </Field>
          <Field label="Work email" error={form.formState.errors.email?.message}>
            <Input
              type="email"
              placeholder="ravi.kumar@abctech.dev"
              {...form.register('email', { required: 'Email is required.' })}
            />
          </Field>
          <Field
            label="Temporary password"
            hint="At least 8 characters with upper case, lower case and a digit."
            error={form.formState.errors.password?.message}
          >
            <Input
              type="password"
              autoComplete="new-password"
              {...form.register('password', {
                required: 'Password is required.',
                minLength: { value: 8, message: 'Use at least 8 characters.' },
              })}
            />
          </Field>
          <Field label="Role" hint="Viewers can only read; engineers can run the full response loop.">
            <Select {...form.register('role')}>
              <option value="engineer">Engineer</option>
              <option value="viewer">Viewer</option>
              <option value="admin">Administrator</option>
            </Select>
          </Field>
          <ErrorNote error={createUser.error} />
        </form>
      </Modal>
    </div>
  );
}
