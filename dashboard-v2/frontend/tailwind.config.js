// Apple-style palette: black, white and gray, with muted status colours.
// The same values are used in src/styles.css and the chart colours in the page files.
const gray = { 50: '#fafafa', 100: '#f5f5f7', 200: '#e8e8ed', 300: '#d2d2d7', 400: '#aeaeb2', 500: '#86868b', 600: '#6e6e73', 700: '#424245', 800: '#2c2c2e', 900: '#1d1d1f', 950: '#111112' };
const family = (tint, soft, mid, dark) => ({ 50: tint, 100: tint, 200: soft, 300: soft, 400: mid, 500: mid, 600: mid, 700: dark, 800: dark, 900: dark });
const red = family('#f8eeec', '#ddb4ae', '#b5574e', '#8e3b34');
const amber = family('#f8f2e6', '#e3cfa8', '#a8803d', '#7a5a22');
const green = family('#edf4ef', '#b9d2c1', '#5a8a6b', '#2f5e43');
const blue = family('#eef2f6', '#bccbda', '#5f7d9c', '#34506d');

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        slate: gray, gray, zinc: gray, neutral: gray,
        red, rose: red, orange: amber, amber, yellow: amber,
        green, emerald: green, teal: green,
        blue, sky: blue, indigo: gray, violet: gray, purple: gray,
      },
    },
  },
  plugins: [],
};
