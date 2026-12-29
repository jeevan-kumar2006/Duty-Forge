/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Noto Sans Kannada"',
          '"Nirmala UI"',
          '"Tunga"',
          'Inter',
          'system-ui',
          '-apple-system',
          '"Segoe UI"',
          'Roboto',
          'sans-serif',
        ],
        mono: [
          '"JetBrains Mono"',
          'ui-monospace',
          'SFMono-Regular',
          'Menlo',
          'Monaco',
          'Consolas',
          'monospace',
        ],
      },
      colors: {
        surface: {
          canvas: 'var(--bg-canvas)',
          DEFAULT: 'var(--bg-surface)',
          subtle: 'var(--bg-subtle)',
          inset: 'var(--bg-inset)',
        },
        ink: {
          primary: 'var(--text-primary)',
          secondary: 'var(--text-secondary)',
          muted: 'var(--text-muted)',
        },
        navy: {
          50: '#f0f4f8',
          100: '#d9e2ec',
          200: '#bcccdc',
          300: '#9fb3c8',
          400: '#829ab1',
          500: '#627d98',
          600: '#486581',
          700: '#334e68',
          800: '#243b53',
          900: '#102a43',
          950: '#0a1929',
        },
        brass: {
          50: '#fefaf0',
          100: '#fcf0d1',
          200: '#f6dda0',
          300: '#eec365',
          400: '#e2a732',
          500: '#c78a1e',
          600: '#a36b16',
          700: '#7f4e14',
        },
      },
    },
  },
  plugins: [],
};
