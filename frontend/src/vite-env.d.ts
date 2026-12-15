/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base path of the API. Same-origin through nginx by default. */
  readonly VITE_API_BASE_URL?: string;
  /** `"true"` builds a demo image that shows the seeded demo accounts on /login. */
  readonly VITE_DEMO_ACCOUNTS?: string;
}
