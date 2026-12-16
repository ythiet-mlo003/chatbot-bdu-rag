/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bdu: {
          50: 'rgb(var(--bdu-50) / <alpha-value>)',
          100: 'rgb(var(--bdu-100) / <alpha-value>)',
          200: 'rgb(var(--bdu-200) / <alpha-value>)',
          300: 'rgb(var(--bdu-300) / <alpha-value>)',
          400: 'rgb(var(--bdu-400) / <alpha-value>)',
          500: 'rgb(var(--bdu-500) / <alpha-value>)',
          600: 'rgb(var(--bdu-600) / <alpha-value>)',
          700: 'rgb(var(--bdu-700) / <alpha-value>)',
          800: 'rgb(var(--bdu-800) / <alpha-value>)',
          900: 'rgb(var(--bdu-900) / <alpha-value>)',
          950: 'rgb(var(--bdu-950) / <alpha-value>)',
        },
      },
      fontFamily: {
        sans: [
          'Inter',
          'system-ui',
          '-apple-system',
          'BlinkMacSystemFont',
          '"Segoe UI"',
          'Roboto',
          'sans-serif',
        ],
      },
    },
  },
  plugins: [],
};
