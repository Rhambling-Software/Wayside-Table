/** @type {import('tailwindcss').Config} */
export default {
  // Dark mode: the `dark` variant is defined in src/index.css against
  // `data-mode="dark"` (build plan §3.1), not here.
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {},
  },
  plugins: [],
};
