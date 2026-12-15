// Loaded for every Vitest run (see vite.config.ts `test.setupFiles`).
// The `/vitest` entry registers the matchers on the global expect object.
import '@testing-library/jest-dom/vitest';

/**
 * jsdom's localStorage is unavailable in some sandboxed runs (accessing it
 * throws, and the failure would be swallowed by every try/catch in the app).
 * The session store is a real dependency of AuthProvider, so tests get a
 * working in-memory stand-in when the real one is not usable.
 */
const memory = new Map<string, string>();
let storageUsable = false;
try {
  window.localStorage.setItem('__agentops_probe__', '1');
  storageUsable = window.localStorage.getItem('__agentops_probe__') === '1';
  window.localStorage.removeItem('__agentops_probe__');
} catch {
  storageUsable = false;
}

if (!storageUsable) {
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key: string) => memory.get(key) ?? null,
      setItem: (key: string, value: string) => {
        memory.set(key, String(value));
      },
      removeItem: (key: string) => {
        memory.delete(key);
      },
      clear: () => memory.clear(),
      key: (index: number) => Array.from(memory.keys())[index] ?? null,
      get length() {
        return memory.size;
      },
    },
  });
}
