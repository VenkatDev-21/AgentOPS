import type { Role } from '@/lib/types';

/**
 * Two roles, two responsibilities: administrators govern access and
 * configuration, developers investigate findings and ship fixes. The accent
 * changes with the signed-in person; the workspace itself is the same.
 */
export interface RoleProfile {
  id: Role;
  designation: 'Admin' | 'Developer';
  workspace: string;
  tagline: string;
  accent: string;
  accentSecondary: string;
}

export const ROLE_PROFILES: Record<Role, RoleProfile> = {
  admin: {
    id: 'admin',
    designation: 'Admin',
    workspace: 'Administration',
    tagline: 'Governance, access and audit across the organization',
    accent: '#8F7CFF',
    accentSecondary: '#25C6DA',
  },
  engineer: {
    id: 'engineer',
    designation: 'Developer',
    workspace: 'Workspace',
    tagline: 'Diagnose issues, review evidence and approve fixes',
    accent: '#2BD4B0',
    accentSecondary: '#25C6DA',
  },
};

export function primaryRole(roles: string[] | undefined): Role {
  if (!roles) return 'engineer';
  if (roles.includes('admin')) return 'admin';
  return 'engineer';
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
