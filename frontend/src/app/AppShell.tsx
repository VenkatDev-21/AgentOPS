import { useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  BellRing,
  ChevronRight,
  FolderGit2,
  LayoutDashboard,
  LogOut,
  Menu,
  Plug,
  ScanSearch,
  Settings2,
  ShieldAlert,
  X,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { api } from '@/lib/api';
import { cx } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import { initials, primaryRole, roleProfile, type RoleProfile } from '@/lib/roles';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Route prefixes that belong to this module. */
  paths: string[];
  /** Shows the live pending-approval count beside the item. */
  badge?: 'approvals';
}

/**
 * Six destinations, one per job the product does: see the state of everything,
 * look after projects, run an analysis, work findings and fixes, connect
 * integrations, administer settings. Every other screen is reached from the
 * module it belongs to rather than competing with it in the sidebar.
 */
const PRIMARY_NAV: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, paths: ['/'] },
  {
    to: '/code/repositories',
    label: 'Projects',
    icon: FolderGit2,
    paths: ['/code/repositories'],
  },
  {
    to: '/code/audit',
    label: 'Analysis',
    icon: ScanSearch,
    paths: ['/code/audit', '/code/scans', '/code/reports/audit'],
  },
  {
    to: '/code/findings',
    label: 'Findings & Fixes',
    icon: ShieldAlert,
    paths: [
      '/code/findings',
      '/code/fixes',
      '/code/patches',
      '/code/approvals',
      '/code/pull-requests',
      '/code/investigations',
    ],
    badge: 'approvals',
  },
  {
    to: '/code/connections',
    label: 'Integrations',
    icon: Plug,
    paths: ['/code/connections', '/code/github'],
  },
  {
    to: '/settings',
    label: 'Settings',
    icon: Settings2,
    paths: ['/settings', '/users', '/audit', '/code/settings'],
  },
];

const TITLES: [RegExp, string][] = [
  [/^\/$/, 'Dashboard'],
  [/^\/code\/repositories\/[^/]+$/, 'Project detail'],
  [/^\/code\/repositories$/, 'Projects'],
  [/^\/code\/findings\/[^/]+$/, 'Finding detail'],
  [/^\/code\/findings$/, 'Findings & Fixes'],
  [/^\/code\/scans\/new$/, 'Run analysis'],
  [/^\/code\/scans\/[^/]+$/, 'Analysis detail'],
  [/^\/code\/scans$/, 'Analysis history'],
  [/^\/code\/investigations$/, 'AI investigations'],
  [/^\/code\/fixes$/, 'Fix proposals'],
  [/^\/code\/patches\/[^/]+$/, 'Patch review'],
  [/^\/code\/approvals$/, 'Approvals'],
  [/^\/code\/pull-requests$/, 'Pull requests'],
  [/^\/code\/activity$/, 'Activity'],
  [/^\/code\/audit$/, 'Analysis'],
  [/^\/code\/connections$/, 'Integrations'],
  [/^\/code\/reports\/audit$/, 'Project analysis report'],
  [/^\/code\/github$/, 'GitHub App'],
  [/^\/code\/settings$/, 'Deployment settings'],
  [/^\/settings$/, 'Settings'],
  [/^\/users$/, 'Team'],
  [/^\/audit$/, 'Audit trail'],
];

function isActivePath(pathname: string, item: NavItem): boolean {
  return item.paths.some((path) =>
    path === '/' ? pathname === '/' : pathname === path || pathname.startsWith(`${path}/`),
  );
}

function Brand({ profile }: { profile: RoleProfile }) {
  return (
    <div className="flex items-center gap-2.5 px-5 py-5">
      <span
        className="flex h-9 w-9 items-center justify-center rounded-xl border"
        style={{
          background: 'var(--accent-soft)',
          borderColor: 'var(--accent-glow)',
          color: 'var(--accent)',
        }}
      >
        <Activity className="h-[18px] w-[18px]" />
      </span>
      <div className="leading-tight">
        <p className="text-sm font-semibold tracking-tight text-ink">AgentOps</p>
        <p className="text-[10px] uppercase tracking-[0.16em] text-muted">{profile.workspace}</p>
      </div>
    </div>
  );
}

function NavRow({
  item,
  pathname,
  pending,
  onNavigate,
}: {
  item: NavItem;
  pathname: string;
  pending: number;
  onNavigate: () => void;
}) {
  const active = isActivePath(pathname, item);
  return (
    <li>
      <Link
        to={item.to}
        onClick={onNavigate}
        aria-current={active ? 'page' : undefined}
        className={cx(
          'relative flex items-center gap-2.5 rounded-lg py-[7px] pl-2.5 pr-2.5 text-[13px]',
          active
            ? 'bg-elevated/85 font-medium text-ink'
            : 'text-sub hover:bg-elevated/45 hover:text-ink',
        )}
      >
        {active ? (
          <span
            aria-hidden
            className="absolute inset-y-[5px] left-0 w-[2px] rounded-full"
            style={{ background: 'var(--accent)' }}
          />
        ) : null}
        <item.icon className={cx('h-4 w-4 shrink-0', active ? 'text-primary' : 'text-muted')} />
        <span className="truncate">{item.label}</span>
        {item.badge === 'approvals' && pending > 0 ? (
          <span className="ml-auto rounded-full bg-warning/15 px-1.5 py-0.5 text-[10px] font-semibold text-warning">
            {pending}
          </span>
        ) : null}
      </Link>
    </li>
  );
}

export function AppShell() {
  const { user, signOut } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const summary = useQuery({
    queryKey: ['code-summary'],
    queryFn: api.code.summary,
    refetchInterval: 30_000,
  });

  const pending = summary.data?.patches_pending_approval ?? 0;
  const roleId = primaryRole(user?.roles);
  const profile = roleProfile(user?.roles);
  const title = TITLES.find(([pattern]) => pattern.test(location.pathname))?.[1] ?? 'AgentOps';
  const closeDrawer = () => setDrawerOpen(false);

  const onSignOut = async () => {
    await signOut();
    navigate('/login', { replace: true });
  };

  return (
    <div data-role={roleId} className="role-surface flex min-h-screen bg-bg">
      {/* Sidebar */}
      <aside
        className={cx(
          'fixed inset-y-0 left-0 z-40 flex w-[248px] flex-col border-r border-line/70',
          'bg-sidebar transition-transform duration-200 lg:translate-x-0',
          drawerOpen ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex items-center justify-between border-b border-line/50">
          <Brand profile={profile} />
          <button
            type="button"
            className="mr-3 rounded-md p-1 text-muted hover:text-ink lg:hidden"
            onClick={closeDrawer}
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-4">
          <ul className="space-y-0.5">
            {PRIMARY_NAV.map((item) => (
              <NavRow
                key={item.to}
                item={item}
                pathname={location.pathname}
                pending={pending}
                onNavigate={closeDrawer}
              />
            ))}
          </ul>
        </nav>

        <div className="border-t border-line/70 px-3 py-3">
          <div className="flex items-center gap-2.5 rounded-lg px-2 py-2">
            <span
              className="flex h-8 w-8 items-center justify-center rounded-full border text-[11px] font-semibold"
              style={{
                background: 'var(--accent-soft)',
                borderColor: 'var(--accent-glow)',
                color: 'var(--accent)',
              }}
            >
              {initials(user?.full_name)}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-ink">{user?.full_name}</p>
              <p className="text-[10px] uppercase tracking-[0.14em] text-muted">
                {profile.designation}
              </p>
            </div>
            <button
              type="button"
              onClick={onSignOut}
              className="rounded-md p-1.5 text-muted transition-colors hover:bg-elevated hover:text-critical"
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {drawerOpen ? (
        <button
          type="button"
          aria-label="Close navigation overlay"
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={closeDrawer}
        />
      ) : null}

      {/* Main */}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-[248px]">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line/60 bg-bg/85 px-4 backdrop-blur-md sm:px-6">
          <button
            type="button"
            className="rounded-md p-1.5 text-muted hover:bg-elevated hover:text-ink lg:hidden"
            onClick={() => setDrawerOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>

          <div className="flex min-w-0 items-center gap-2 text-xs text-muted">
            <span className="hidden items-center gap-1.5 sm:inline-flex">
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ background: 'var(--accent)' }}
              />
              {profile.workspace}
            </span>
            <ChevronRight className="hidden h-3.5 w-3.5 sm:inline" />
            <span className="truncate font-medium text-ink">{title}</span>
          </div>

          <div className="ml-auto flex items-center gap-2">
            <Link
              to="/code/approvals"
              className="relative rounded-lg border border-line/70 p-2 text-sub transition-colors hover:border-primary/40 hover:text-ink"
              aria-label={`${pending} approvals waiting`}
              title="Pending approvals"
            >
              <BellRing className="h-4 w-4" />
              {pending > 0 ? (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-warning px-1 text-[10px] font-semibold text-bg">
                  {pending}
                </span>
              ) : null}
            </Link>

            <div className="hidden h-6 w-px bg-line/70 sm:block" />

            {/* Signed-in identity */}
            <div className="flex items-center gap-2.5 rounded-xl border border-line/60 bg-surface/50 py-1 pl-1 pr-1 sm:pr-3">
              <span
                className="relative flex h-8 w-8 items-center justify-center rounded-lg border text-[11px] font-semibold"
                style={{
                  background: 'var(--accent-soft)',
                  borderColor: 'var(--accent-glow)',
                  color: 'var(--accent)',
                }}
              >
                {initials(user?.full_name)}
                <span className="absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full bg-success ring-2 ring-bg" />
              </span>
              <div className="hidden leading-tight sm:block">
                <p className="max-w-[170px] truncate text-xs font-medium text-ink">
                  {user?.full_name}
                </p>
                <p className="text-[10px] uppercase tracking-[0.16em] text-muted">
                  {profile.designation}
                </p>
              </div>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>

        <footer className="border-t border-line/60 px-4 py-3 text-[11px] text-muted sm:px-6 lg:px-8">
          AgentOps Intelligence · Evidence first. AI second. Human approval before changes.
        </footer>
      </div>
    </div>
  );
}
