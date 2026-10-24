/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./app/templates/**/*.html",
    "./app/static/js/**/*.js",
  ],
  theme: {
    extend: {
      colors: {
        radar: {
          bg: "#0a0f0d",
          panel: "#0f1a16",
          border: "#1c2b26",
          accent: "#22c55e",
          accentSoft: "#16a34a",
          text: "#e5f2ec",
          muted: "#9db3aa",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
      },
    },
  },
  // Category badge classes and colors assembled by Jinja from a fixed list.
  // The scanner cannot infer those complete utility names from the template.
  safelist: [
    ...["purple", "indigo", "cyan", "blue", "teal", "pink", "sky", "orange", "rose", "emerald"].flatMap((color) => [
      `bg-${color}-500/20`,
      `text-${color}-400`,
      `border-${color}-500/30`,
    ]),
  ],
};
