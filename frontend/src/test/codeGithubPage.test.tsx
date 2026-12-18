import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  GithubDiscovery,
  GithubInstallation,
  GithubRepoSelection,
  GithubStatus,
} from '@/lib/codeTypes';

const mocks = vi.hoisted(() => ({
  status: vi.fn(),
  installations: vi.fn(),
  connect: vi.fn(),
  disconnect: vi.fn(),
  discover: vi.fn(),
  sync: vi.fn(),
}));

vi.mock('@/lib/api', () => ({
  api: {
    code: {
      github: mocks,
    },
  },
}));

import { CodeGithubPage } from '@/pages/CodeGithubPage';

const CREATED_AT = '2026-12-01T10:00:00.000Z';
const SYNCED_AT = '2026-12-02T12:00:00.000Z';

function makeStatus(overrides: Partial<GithubStatus> = {}): GithubStatus {
  return {
    configured: true,
    missing_settings: [],
    app_slug: 'agentops-intel',
    install_url: 'https://github.com/apps/agentops-intel/installations/new',
    webhook_path: '/api/v1/webhooks/github',
    installations: 1,
    repositories: 2,
    docs: 'docs/GITHUB_APP_SETUP.md',
    note: 'Installation tokens are minted on the server and expire after one hour.',
    ...overrides,
  };
}

function makeInstallation(overrides: Partial<GithubInstallation> = {}): GithubInstallation {
  return {
    id: 'inst-1',
    installation_id: 4242,
    account_login: 'acme-inc',
    account_type: 'Organization',
    status: 'active',
    repository_selection: 'all',
    permissions: { contents: 'write', pull_requests: 'write' },
    suspended_at: null,
    last_synced_at: null,
    created_at: CREATED_AT,
    ...overrides,
  };
}

function makeRepo(overrides: Partial<GithubRepoSelection> = {}): GithubRepoSelection {
  return {
    github_repo_id: 101,
    full_name: 'acme-inc/payments-api',
    default_branch: 'main',
    private: true,
    language: 'Python',
    html_url: 'https://github.com/acme-inc/payments-api',
    clone_url: 'https://github.com/acme-inc/payments-api.git',
    description: 'Payments service',
    archived: false,
    ...overrides,
  };
}

function makeDiscovery(
  repositories: GithubRepoSelection[],
  overrides: Partial<GithubDiscovery> = {},
): GithubDiscovery {
  return {
    installation_id: 4242,
    account_login: 'acme-inc',
    total: repositories.length,
    repositories,
    note: 'Discovered with the installation token.',
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderPage(initialEntry = '/code/github') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <LocationProbe />
        <Routes>
          <Route path="/code/github" element={<CodeGithubPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CodeGithubPage', () => {
  beforeEach(() => {
    for (const mock of Object.values(mocks)) {
      mock.mockReset();
    }
    mocks.status.mockResolvedValue(makeStatus());
    mocks.installations.mockResolvedValue([makeInstallation()]);
  });

  afterEach(() => {
    cleanup();
  });

  it('shows a loading state while the Configuration and installations requests are in flight', () => {
    mocks.status.mockReturnValue(new Promise(() => {}));
    mocks.installations.mockReturnValue(new Promise(() => {}));
    renderPage();

    expect(screen.getByText('Checking GitHub App configuration')).toBeInTheDocument();
    expect(screen.queryByText('App configuration')).not.toBeInTheDocument();
  });

  it('shows the status error without rendering a fabricated configuration', async () => {
    mocks.status.mockRejectedValue(new Error('GitHub App status unavailable'));
    mocks.installations.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText('GitHub App status unavailable')).toBeInTheDocument();
    expect(screen.queryByText('App configuration')).not.toBeInTheDocument();
    expect(screen.queryByText('No installations registered')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Install GitHub App/i })).toBeDisabled();
  });

  it('reports missing settings and the unconfigured empty state without inventing a connection', async () => {
    mocks.status.mockResolvedValue(
      makeStatus({
        configured: false,
        missing_settings: ['GITHUB_APP_ID', 'GITHUB_APP_PRIVATE_KEY', 'GITHUB_WEBHOOK_SECRET'],
        app_slug: null,
        install_url: null,
        installations: 0,
        repositories: 0,
        note: 'Set the missing values before installing the App.',
      }),
    );
    mocks.installations.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText('App configuration')).toBeInTheDocument();
    expect(screen.getByText('not configured')).toBeInTheDocument();
    expect(screen.getByText('GITHUB_APP_ID')).toBeInTheDocument();
    expect(screen.getByText('GITHUB_APP_PRIVATE_KEY')).toBeInTheDocument();
    expect(screen.getByText('GITHUB_WEBHOOK_SECRET')).toBeInTheDocument();
    expect(screen.getByText('Set the missing values before installing the App.')).toBeInTheDocument();
    expect(screen.queryByText('None — the App is configured.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Install GitHub App/i })).toBeDisabled();

    expect(screen.getByText('0 installation(s) · 0 linked repositories')).toBeInTheDocument();
    expect(screen.getByText('No installations registered')).toBeInTheDocument();
    expect(
      screen.getByText(/Configure the GitHub App environment values first/),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Review settings' })).toHaveAttribute(
      'href',
      '/code/settings',
    );
  });

  it('renders configured status, the install link and every installation it was given', async () => {
    mocks.status.mockResolvedValue(makeStatus({ installations: 2, repositories: 3 }));
    mocks.installations.mockResolvedValue([
      makeInstallation(),
      makeInstallation({
        id: 'inst-2',
        installation_id: 5151,
        account_login: 'octo-org',
        account_type: 'User',
        repository_selection: 'selected',
        suspended_at: SYNCED_AT,
        last_synced_at: SYNCED_AT,
      }),
    ]);
    renderPage();

    expect(await screen.findByText('acme-inc')).toBeInTheDocument();
    expect(screen.getByText('configured')).toBeInTheDocument();
    expect(screen.getByText('None — the App is configured.')).toBeInTheDocument();
    expect(screen.getByText('agentops-intel')).toBeInTheDocument();
    expect(screen.getByText('/api/v1/webhooks/github')).toBeInTheDocument();
    expect(
      screen.getByText('Installation tokens are minted on the server and expire after one hour.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Install GitHub App/i })).toHaveAttribute(
      'href',
      'https://github.com/apps/agentops-intel/installations/new',
    );
    expect(screen.getByText('2 installation(s) · 3 linked repositories')).toBeInTheDocument();

    expect(screen.getByText('acme-inc')).toBeInTheDocument();
    expect(screen.getByText('Organization')).toBeInTheDocument();
    expect(screen.getAllByText('active')).toHaveLength(2);
    expect(screen.getByText('#4242')).toBeInTheDocument();
    expect(screen.getByText(/all repositories · last synced never/)).toBeInTheDocument();

    expect(screen.getByText('octo-org')).toBeInTheDocument();
    expect(screen.getByText('User')).toBeInTheDocument();
    expect(screen.getByText('suspended')).toBeInTheDocument();
    expect(screen.getByText('#5151')).toBeInTheDocument();
    expect(
      screen.getByText(/selected repositories · last synced .+ · registered/),
    ).toBeInTheDocument();

    expect(screen.getAllByText('docs/GITHUB_APP_SETUP.md')).toHaveLength(2);
  });

  it('explains how to connect when configured but no installation is registered', async () => {
    mocks.status.mockResolvedValue(makeStatus({ installations: 0, repositories: 0 }));
    mocks.installations.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText('No installations registered')).toBeInTheDocument();
    expect(
      screen.getByText('Install the GitHub App, or register an installation id you already have.'),
    ).toBeInTheDocument();
  });

  it('verifies and registers an installation id, then refreshes the status and list', async () => {
    mocks.status
      .mockResolvedValueOnce(makeStatus({ installations: 0, repositories: 0 }))
      .mockResolvedValue(makeStatus());
    mocks.installations.mockResolvedValueOnce([]).mockResolvedValue([makeInstallation()]);
    mocks.connect.mockResolvedValue(makeInstallation());
    renderPage();

    const input = await screen.findByPlaceholderText('12345678');
    const button = screen.getByRole('button', { name: /Verify and register/i });
    expect(button).toBeDisabled();

    fireEvent.change(input, { target: { value: 'abc4242x' } });
    expect(input).toHaveValue('4242');
    expect(button).toBeEnabled();

    fireEvent.click(button);
    await waitFor(() => expect(mocks.connect).toHaveBeenCalledWith(4242));
    expect(await screen.findByText('acme-inc')).toBeInTheDocument();
    expect(screen.getByText('1 installation(s) · 2 linked repositories')).toBeInTheDocument();
    expect(input).toHaveValue('');
  });

  it('shows the server error when registering an installation fails and keeps the id', async () => {
    mocks.connect.mockRejectedValue(new Error('GitHub did not confirm installation 999'));
    renderPage();

    const input = await screen.findByPlaceholderText('12345678');
    fireEvent.change(input, { target: { value: '999' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and register/i }));

    expect(await screen.findByText('GitHub did not confirm installation 999')).toBeInTheDocument();
    expect(input).toHaveValue('999');
  });

  it('discovers repositories, lets an operator select one and syncs only that selection', async () => {
    const pending = deferred<GithubDiscovery>();
    mocks.discover.mockReturnValue(pending.promise);
    mocks.sync.mockResolvedValue({ added: 1, updated: 0, total: 2 });
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /Discover/i }));
    await waitFor(() => expect(mocks.discover).toHaveBeenCalledWith(4242));
    const dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });
    expect(within(dialog).getByText('Asking GitHub for repositories')).toBeInTheDocument();

    pending.resolve(
      makeDiscovery([
        makeRepo(),
        makeRepo({
          github_repo_id: 102,
          full_name: 'acme-inc/legacy-tool',
          private: false,
          archived: true,
          language: null,
          html_url: null,
          description: '',
        }),
      ]),
    );
    await waitFor(() =>
      expect(within(dialog).getByText('acme-inc/payments-api')).toBeInTheDocument(),
    );
    expect(
      within(dialog).getByText(/acme-inc · 2 repositories · Discovered with the installation token\./),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('acme-inc/legacy-tool')).toBeInTheDocument();
    expect(within(dialog).getByText('private')).toBeInTheDocument();
    expect(within(dialog).getByText('archived')).toBeInTheDocument();
    expect(within(dialog).getByText(/Python · main · Payments service/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(/unknown language · main · no description/),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('link')).toHaveAttribute(
      'href',
      'https://github.com/acme-inc/payments-api',
    );

    const checkboxes = within(dialog).getAllByRole('checkbox');
    expect(checkboxes).toHaveLength(2);
    expect(within(dialog).getByRole('button', { name: 'Sync all discovered' })).toBeEnabled();

    fireEvent.click(checkboxes[0]);
    expect(within(dialog).getByRole('button', { name: 'Sync 1 selected' })).toBeInTheDocument();
    fireEvent.click(checkboxes[0]);
    expect(within(dialog).getByRole('button', { name: 'Sync all discovered' })).toBeInTheDocument();
    fireEvent.click(checkboxes[0]);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Sync 1 selected' }));
    await waitFor(() => expect(mocks.sync).toHaveBeenCalledWith(4242, [101]));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(
      screen.getByText(
        'Sync complete: 1 added, 0 updated, 2 repositories visible to the installation.',
      ),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'dismiss' }));
    expect(screen.queryByText(/Sync complete/)).not.toBeInTheDocument();
  });

  it('renders the discover empty state and disables sync when no repositories are returned', async () => {
    mocks.discover.mockResolvedValue(
      makeDiscovery([], { note: 'No repositories visible to this installation.' }),
    );
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /Discover/i }));
    const dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });

    expect(
      await within(dialog).findByText('The installation returned no repositories.'),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        /acme-inc · 0 repositories · No repositories visible to this installation\./,
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Sync all discovered' })).toBeDisabled();
  });

  it('shows discovery errors verbatim and allows closing the dialog', async () => {
    mocks.discover.mockRejectedValue(new Error('GitHub rejected the installation token (401)'));
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /Discover/i }));
    const dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });

    expect(
      await within(dialog).findByText('GitHub rejected the installation token (401)'),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Sync all discovered' })).toBeDisabled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('surfaces a Sync all failure on the page and clears it when discover is reopened', async () => {
    mocks.sync.mockRejectedValueOnce(new Error('GitHub API rate limit exceeded'));
    mocks.discover.mockResolvedValue(makeDiscovery([makeRepo()]));
    renderPage();

    await screen.findByText('acme-inc');
    fireEvent.click(screen.getByRole('button', { name: /^Sync all$/i }));
    await waitFor(() => expect(mocks.sync).toHaveBeenCalledWith(4242, undefined));
    expect(await screen.findByText('GitHub API rate limit exceeded')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Discover/i }));
    const dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });
    await waitFor(() =>
      expect(within(dialog).getByText('acme-inc/payments-api')).toBeInTheDocument(),
    );
    expect(screen.queryByText('GitHub API rate limit exceeded')).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('clears a failed modal sync and its selection when the dialog is closed and reopened', async () => {
    mocks.discover.mockResolvedValue(makeDiscovery([makeRepo()]));
    mocks.sync.mockRejectedValueOnce(new Error('Repository selection could not be synchronised'));
    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: /Discover/i }));
    let dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });
    await waitFor(() =>
      expect(within(dialog).getByText('acme-inc/payments-api')).toBeInTheDocument(),
    );

    fireEvent.click(within(dialog).getByRole('checkbox'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Sync 1 selected' }));
    expect(
      await within(dialog).findByText('Repository selection could not be synchronised'),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(
      screen.queryByText('Repository selection could not be synchronised'),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Discover/i }));
    dialog = await screen.findByRole('dialog', { name: 'Discover repositories' });
    await waitFor(() =>
      expect(within(dialog).getByText('acme-inc/payments-api')).toBeInTheDocument(),
    );
    expect(
      within(dialog).queryByText('Repository selection could not be synchronised'),
    ).not.toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Sync all discovered' })).toBeInTheDocument();
    expect(within(dialog).getByRole('checkbox')).not.toBeChecked();
  });

  it('confirms disconnect, keeps failures visible and clears stale errors on reopen', async () => {
    mocks.status
      .mockResolvedValueOnce(makeStatus())
      .mockResolvedValue(makeStatus({ installations: 0, repositories: 0 }));
    mocks.installations.mockResolvedValueOnce([makeInstallation()]).mockResolvedValue([]);
    mocks.disconnect.mockRejectedValueOnce(new Error('Installation could not be disconnected'));
    renderPage();

    await screen.findByText('acme-inc');
    fireEvent.click(screen.getByRole('button', { name: /^Disconnect$/i }));
    let dialog = await screen.findByRole('dialog', { name: 'Disconnect installation' });
    expect(within(dialog).getByText(/Installation #4242\./)).toBeInTheDocument();
    expect(
      within(dialog).getByText(/No new scans or pull requests will be attempted/),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(mocks.disconnect).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /^Disconnect$/i }));
    dialog = await screen.findByRole('dialog', { name: 'Disconnect installation' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => expect(mocks.disconnect).toHaveBeenCalledWith(4242));
    expect(
      await within(dialog).findByText('Installation could not be disconnected'),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /^Disconnect$/i }));
    dialog = await screen.findByRole('dialog', { name: 'Disconnect installation' });
    expect(
      within(dialog).queryByText('Installation could not be disconnected'),
    ).not.toBeInTheDocument();

    mocks.disconnect.mockResolvedValue(makeInstallation({ status: 'disconnected' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => expect(mocks.disconnect).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText('No installations registered')).toBeInTheDocument();
  });

  it('shows the install callback result banner and strips the query parameters', async () => {
    renderPage('/code/github?github=connected&installation_id=4242');

    expect(
      await screen.findByText(
        'Installation 4242 recorded. Discover its repositories to register them.',
      ),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe('/code/github'),
    );

    fireEvent.click(screen.getByRole('button', { name: 'dismiss' }));
    expect(screen.queryByText(/Installation 4242 recorded/)).not.toBeInTheDocument();
  });

  it('shows a failed install callback reason without claiming success', async () => {
    renderPage('/code/github?github=error&reason=state-mismatch&installation_id=4242');

    expect(
      await screen.findByText('GitHub installation did not complete: state mismatch.'),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe('/code/github'),
    );
    expect(screen.queryByText(/Installation .* recorded/)).not.toBeInTheDocument();
  });
});
