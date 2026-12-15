import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  BadgeCheck,
  BellRing,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Code2,
  FileCheck2,
  FileDiff,
  FileText,
  FolderGit2,
  GitBranch,
  GitPullRequest,
  Github,
  LayoutDashboard,
  LogOut,
  Menu,
  ScanLine,
  ScrollText,
  Server,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Siren,
  Sparkles,
  TerminalSquare,
  Users,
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
  adminOnly?: boolean;
  /** Shows the live approval count beside the item. */
  badge?: 'approvals';
  /** Destinations that belong to this module, never a peer of it. */
  children?: NavItem[];
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

/**
 * The five modules this product is. Anything that is not one of them lives
 * under Advanced or Administration, so the sidebar answers a single question:
 * what am I here to do? Two rules keep it honest — no label appears twice, and
 * a route can only ever belong to one module.
 */
const PRIMARY_NAV: NavItem[] = [
  { to: '/', label: 'Security overview', icon: LayoutDashboard },
  { to: '/incidents', label: 'Incidents', icon: Siren },
  { to: '/investigations', label: 'AI investigation', icon: Sparkles },
  { to: '/approvals', label: 'Remediation & approval', icon: ShieldCheck, badge: 'approvals' },
  {
    to: '/reports',
    label: 'Reports & audit',
    icon: FileText,
    // Audit is the trail behind the reports, so it hangs off the module instead
    // of competing with it.
    children: [{ to: '/audit', label: 'Audit trail', icon: ScrollText, adminOnly: true }],
  },
];

/** Dense, occasionally-used surfaces. Collapsed by default; still one click away. */
const ADVANCED_NAV: NavGroup[] = [
  {
    label: 'Code security',
    items: [
      { to: '/code', label: 'Code overview', icon: Code2 },
      { to: '/code/repositories', label: 'Repositories', icon: FolderGit2 },
      { to: '/code/findings', label: 'Findings', icon: ShieldAlert },
      { to: '/code/scans', label: 'Scan history', icon: ScanLine },
      { to: '/code/investigations', label: 'Code investigations', icon: Sparkles },
    ],
  },
  {
    label: 'Fix pipeline',
    items: [
      { to: '/code/fixes', label: 'Fix proposals', icon: FileDiff },
      { to: '/code/validation', label: 'Validation', icon: FileCheck2 },
      { to: '/code/approvals', label: 'Patch approvals', icon: BadgeCheck },
      { to: '/code/pull-requests', label: 'Pull requests', icon: GitPullRequest },
      { to: '/code/activity', label: 'Code activity', icon: Activity },
    ],
  },
  {
    label: 'Telemetry & knowledge',
    items: [
      { to: '/logs', label: 'Log ingestion', icon: TerminalSquare },
      { to: '/services', label: 'Services', icon: Server },
      { to: '/service-map', label: 'Service map', icon: GitBranch },
      { to: '/knowledge', label: 'Runbooks', icon: BookOpen },
    ],
  },
];

/** Administration is a role, not a module: only administrators see this group. */
const ADMIN_NAV: NavItem[] = [
  { to: '/users', label: 'People & roles', icon: Users },
  { to: '/code/github', label: 'GitHub App', icon: Github },
  { to: '/code/settings', label: 'Code settings', icon: Settings2 },
];

const ADVANCED_ROOTS = [
  '/code/repositories',
  '/code/findings',
  '/code/scans',
  '/code/investigations',
  '/code/fixes',
  '/code/patches',
  '/code/validation',
  '/code/approvals',
  '/code/pull-requests',
  '/code/activity',
  '/logs',
  '/services',
  '/service-map',
  '/knowledge',
];

const isAdvancedPath = (path: string) =>
  path === '/code' || ADVANCED_ROOTS.some((root) => path === root || path.startsWith(`${root}/`));

const TITLES: [RegExp, string][] = [
  [/^\/$/, 'Security overview'],
  [/^\/code\/repositories\/[^/]+$/, 'Repository detail'],
  [/^\/code\/repositories$/, 'Repositories'],
  [/^\/code\/health$/, 'Code health'],
  [/^\/code\/findings\/[^/]+$/, 'Finding detail'],
  [/^\/code\/findings$/, 'Findings explorer'],
  [/^\/code\/scans\/new$/, 'Scan center'],
  [/^\/code\/scans\/[^/]+$/, 'Scan detail'],
  [/^\/code\/scans$/, 'Scan history'],
  [/^\/code\/investigations$/, 'Code investigation runs'],
  [/^\/code\/fixes$/, 'Fix proposals'],
  [/^\/code\/patches\/[^/]+$/, 'Patch review'],
  [/^\/code\/approvals$/, 'Patch approvals'],
  [/^\/code\/validation$/, 'Validation queue'],
  [/^\/code\/pull-requests$/, 'Pull requests'],
  [/^\/code\/activity$/, 'Code activity'],
  [/^\/code\/reports$/, 'Portfolio report'],
  [/^\/code\/github$/, 'GitHub connections'],
  [/^\/code\/settings$/, 'Code settings'],
  [/^\/code$/, 'Code overview'],
  [/^\/incidents\/[^/]+$/, 'Incident detail'],
  [/^\/incidents$/, 'Incidents'],
  [/^\/investigations\/[^/]+$/, 'Investigation run'],
  [/^\/investigations$/, 'AI investigation'],
  [/^\/approvals$/, 'Remediation & approval'],
  [/^\/logs$/, 'Log ingestion'],
  [/^\/services$/, 'Service monitoring'],
  [/^\/service-map$/, 'Service map'],
  [/^\/knowledge$/, 'Knowledge base'],
  [/^\/reports$/, 'Reports & audit'],
  [/^\/users$/, 'People & roles'],
  [/^\/audit$/, 'Audit trail'],
];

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

/** One row, used by every group so the hierarchy reads the same everywhere. */
function NavRow({
  item,
  pending,
  onNavigate,
  nested = false,
}: {
  item: NavItem;
  pending: number;
  onNavigate: () => void;
  nested?: boolean;
}) {
  return (
    <li>
      <NavLink
        to={item.to}
        end={item.to === '/' || item.to === '/code'}
        onClick={onNavigate}
        className={({ isActive }) =>
          cx(
            'relative flex items-center gap-2.5 rounded-lg py-[7px] pr-2.5 text-[13px]',
            nested ? 'pl-8' : 'pl-2.5',
            isActive
              ? 'bg-elevated/85 font-medium text-ink'
              : 'text-sub hover:bg-elevated/45 hover:text-ink',
          )
        }
      >
        {({ isActive }) => (
          <>
            {isActive ? (
              <span
                aria-hidden
                className="absolute inset-y-[5px] left-0 w-[2px] rounded-full"
                style={{ background: 'var(--accent)' }}
              />
            ) : null}
            <item.icon
              className={cx('h-4 w-4 shrink-0', isActive ? 'text-primary' : 'text-muted')}
            />
            <span className="truncate">{item.label}</span>
            {item.badge === 'approvals' && pending > 0 ? (
              <span className="ml-auto rounded-full bg-warning/15 px-1.5 py-0.5 text-[10px] font-semibold text-warning">
                {pending}
              </span>
            ) : null}
          </>
        )}
      </NavLink>
      {item.children && item.children.length > 0 ? (
        <ul className="mt-0.5 space-y-0.5">
          {item.children.map((child) => (
            <NavRow
              key={child.to}
              item={child}
              pending={pending}
              onNavigate={onNavigate}
              nested
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export function AppShell() {
  const { user, signOut, can } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);
  // null means "follow the route": the group opens itself when you land inside it.
  const [advancedOpen, setAdvancedOpen] = useState<boolean | null>(null);

  const approvals = useQuery({
    queryKey: ['approval-queue'],
    queryFn: api.approvals.queue,
    refetchInterval: 20_000,
  });

  const pending = approvals.data?.pending ?? 0;
  const roleId = primaryRole(user?.roles);
  const profile = roleProfile(user?.roles);
  const title = TITLES.find(([pattern]) => pattern.test(location.pathname))?.[1] ?? 'AgentOps';

  const maySee = (item: NavItem) => !item.adminOnly || can('admin');
  const primary = PRIMARY_NAV.filter(maySee).map((item) => ({
    ...item,
    children: item.children?.filter(maySee),
  }));

  const advancedActive = isAdvancedPath(location.pathname);
  const showAdvanced = advancedOpen ?? advancedActive;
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
            {primary.map((item) => (
              <NavRow key={item.to} item={item} pending={pending} onNavigate={closeDrawer} />
            ))}
          </ul>

          {can('admin') ? (
            <div className="mt-6">
              <p className="px-2 pb-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted/60">
                Administration
              </p>
              <ul className="space-y-0.5">
                {ADMIN_NAV.map((item) => (
                  <NavRow key={item.to} item={item} pending={pending} onNavigate={closeDrawer} />
                ))}
              </ul>
            </div>
          ) : null}

          <div className="mt-6 border-t border-line/50 pt-3">
            <button
              type="button"
              onClick={() => setAdvancedOpen(!showAdvanced)}
              aria-expanded={showAdvanced}
              aria-controls="advanced-navigation"
              className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted/60 transition-colors hover:text-sub"
            >
              <ChevronDown
                className={cx(
                  'h-3.5 w-3.5 transition-transform duration-200',
                  showAdvanced ? 'rotate-0' : '-rotate-90',
                )}
              />
              Advanced
              {advancedActive && !showAdvanced ? (
                <span
                  aria-hidden
                  className="ml-auto h-1.5 w-1.5 rounded-full"
                  style={{ background: 'var(--accent)' }}
                />
              ) : null}
            </button>

            {showAdvanced ? (
              <div id="advanced-navigation" className="mt-2 space-y-3">
                {ADVANCED_NAV.map((group) => (
                  <div key={group.label}>
                    <p className="px-2 pb-1 text-[10px] uppercase tracking-[0.14em] text-muted/50">
                      {group.label}
                    </p>
                    <ul className="space-y-0.5">
                      {group.items.map((item) => (
                        <NavRow
                          key={item.to}
                          item={item}
                          pending={pending}
                          onNavigate={closeDrawer}
                        />
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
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
            <button
              type="button"
              onClick={() => navigate('/approvals')}
              className="relative rounded-lg border border-line/70 p-2 text-sub transition-colors hover:border-primary/40 hover:text-ink"
              aria-label={`${pending} approvals waiting`}
              title="Approval queue"
            >
              <BellRing className="h-4 w-4" />
              {pending > 0 ? (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-warning px-1 text-[10px] font-semibold text-bg">
                  {pending}
                </span>
              ) : null}
            </button>

            <div className="hidden h-6 w-px bg-line/70 sm:block" />

            {/* Signed-in identity: the person, and the desk they are sitting at. */}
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
          AgentOps Intelligence · investigate faster, resolve smarter, operate confidently
        </footer>
      </div>
    </div>
  );
}
