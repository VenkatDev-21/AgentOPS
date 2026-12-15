import type { Config } from 'tailwindcss';

/**
 * The palette is the product's identity: a calm, dark operations surface with a
 * single cyan accent. Colours are declared once here so every screen uses the
 * same tokens instead of ad-hoc hex values.
 */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#080D17',
        sidebar: '#0B1220',
        surface: '#101A2B',
        elevated: '#142136',
        line: '#26364C',
        ink: '#E8EEF7',
        sub: '#91A1B8',
        muted: '#66758C',
        primary: '#25C6DA',
        cyan: '#12A9C1',
        success: '#27C58B',
        warning: '#E8AA4A',
        critical: '#F06464',
        info: '#6FA8FF',
      },
      fontFamily: {
        sans: ['Inter', 'Geist', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'IBM Plex Mono', 'ui-monospace', 'monospace'],
      },
      borderRadius: {
        xl: '0.875rem',
        '2xl': '1.125rem',
      },
      boxShadow: {
        card: '0 1px 0 0 rgba(232,238,247,0.03) inset, 0 18px 40px -28px rgba(0,0,0,0.9)',
        glow: '0 0 0 1px rgba(37,198,218,0.35), 0 12px 36px -18px rgba(37,198,218,0.45)',
      },
      keyframes: {
        pulseRing: {
          '0%': { boxShadow: '0 0 0 0 rgba(37,198,218,0.45)' },
          '70%': { boxShadow: '0 0 0 10px rgba(37,198,218,0)' },
          '100%': { boxShadow: '0 0 0 0 rgba(37,198,218,0)' },
        },
        fadeUp: {
          from: { opacity: '0', transform: 'translateY(6px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
      },
      animation: {
        'pulse-ring': 'pulseRing 2s ease-out infinite',
        'fade-up': 'fadeUp 220ms ease-out both',
      },
    },
  },
  plugins: [],
} satisfies Config;
