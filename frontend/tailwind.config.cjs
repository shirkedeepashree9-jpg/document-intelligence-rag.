module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { nova: { navy: "#102238", teal: "#087b73", ink: "#172d43", soft: "#edf5f5" } },
      fontFamily: { sans: ["Inter", "system-ui", "-apple-system", "BlinkMacSystemFont", "Segoe UI", "sans-serif"] },
    },
  },
};
