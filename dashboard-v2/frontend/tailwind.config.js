// Apple-style palette: white, black and gray, with one blue accent and soft status colours.
// The same values are used in src/styles.css and the chart colours in the page files.
const gray = { 50: '#fafafa', 100: '#f5f5f7', 200: '#e8e8ed', 300: '#d2d2d7', 400: '#aeaeb2', 500: '#86868b', 600: '#6e6e73', 700: '#424245', 800: '#2c2c2e', 900: '#1d1d1f', 950: '#111112' };
const family = (tint, soft, mid, dark) => ({ 50: tint, 100: tint, 200: soft, 300: soft, 400: mid, 500: mid, 600: mid, 700: dark, 800: dark, 900: dark });
const red = family('#fcefee', '#f2c2bf', '#d9534f', '#b03a35');
const amber = family('#fdf5e9', '#f3d6ac', '#e09a3e', '#a8681c');
const green = family('#edf7f1', '#bfe2cc', '#3fa46a', '#2a7d4f');
const blue = family('#edf4fc', '#bcd6f3', '#2b7bd9', '#1f63b8');

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        slate: gray, gray, zinc: gray, neutral: gray,
        red, rose: red, orange: amber, amber, yellow: amber,
        green, emerald: green, teal: green,
        blue, sky: blue, indigo: blue, violet: blue, purple: blue,
      },
    },
  },
  plugins: [],
};
