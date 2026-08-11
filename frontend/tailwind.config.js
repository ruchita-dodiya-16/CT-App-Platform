/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: { DEFAULT: '#06060b', 2: '#0c0c14', 3: '#12121e', 4: '#1a1a2e' },
        surface: { DEFAULT: '#0f0f1a', 2: '#161625', 3: '#1c1c30' },
        border: { DEFAULT: '#1e1e35', hover: '#2a2a4a' },
        text: { DEFAULT: '#e4e4f0', 2: '#9494b0', 3: '#5a5a75' },
        accent: { DEFAULT: '#6366f1', 2: '#818cf8', glow: '#6366f140' },
        cyan: { DEFAULT: '#22d3ee', glow: '#22d3ee30' },
        emerald: { DEFAULT: '#34d399', glow: '#34d39930' },
        amber: { DEFAULT: '#fbbf24', glow: '#fbbf2430' },
        rose: { DEFAULT: '#fb7185', glow: '#fb718530' },
        violet: { DEFAULT: '#a78bfa', glow: '#a78bfa30' },
      },
      fontFamily: {
        sans: ['Outfit', 'sans-serif'],
        display: ['Space Grotesk', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
      borderRadius: { lg: '16px', md: '12px', sm: '8px' },
    },
  },
  plugins: [],
};
