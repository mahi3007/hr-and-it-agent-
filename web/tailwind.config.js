/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter Tight"', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      colors: {
        ally: {
          bg: '#eeeef4',
          ink: '#0b0b10',
          ink2: '#5d5d6b',
          pink: '#c80f72',
          pinkbright: '#e5389e',
          mint: '#3be58e',
          pur: '#8b5cf6',
        },
      },
    },
  },
  plugins: [],
};
