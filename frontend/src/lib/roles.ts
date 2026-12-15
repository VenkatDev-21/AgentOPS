import type { Role } from '@/lib/types';

/**
 * Each role is a different workspace, not just a permission set: the accent,
 * the home screen and the navigation order all change with the signed-in person.
 */
export interface RoleProfile {
  id: Role;
  designation: 'Admin' | 'Engineer' | 'Viewer';
  workspace: string;
  tagline: string;
  accent: string;
  accentSecondary: string;
}

export const ROLE_PROFILES: Record<Role, RoleProfile> = {
  admin: {
    id: 'admin',
    designation: 'Admin',
    workspace: 'Command deck',
    tagline: 'Governance, access and audit across the organisation',
    accent: '#8F7CFF',
    accentSecondary: '#25C6DA',
  },
  engineer: {
    id: 'engineer',
    designation: 'Engineer',
    workspace: 'Response cockpit',
    tagline: 'Declare, investigate and remediate live incidents',
    accent: '#2BD4B0',
    accentSecondary: '#25C6DA',
  },
  viewer: {
    id: 'viewer',
    designation: 'Viewer',
    workspace: 'Signal room',
    tagline: 'A read-only briefing on service health and outcomes',
    accent: '#E8AA4A',
    accentSecondary: '#8FB6FF',
  },
};

export function primaryRole(roles: string[] | undefined): Role {
  if (!roles) return 'viewer';
  if (roles.includes('admin')) return 'admin';
  if (roles.includes('engineer')) return 'engineer';
  return 'viewer';
}

export function roleProfile(roles: string[] | undefined): RoleProfile {
  return ROLE_PROFILES[primaryRole(roles)];
}

export function initials(name: string | null | undefined): string {
  if (!name) return '—';
  return name
    .split(' ')
    .filter(Boolean)
    .map((part) => part[0])
    .slice(0, 2)
    .join('')
    .toUpperCase();
}
