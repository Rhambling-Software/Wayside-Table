- **[webapp] The web fonts are back.** No production build had shipped a
  font file since the design system moved to self-hosted fontsource faces, so
  every page rendered in the browser's fallback sans-serif: Tailwind's PostCSS
  pass lost the path Vite needed to find the font files, and Vite only warns
  about that. The faces are now imported from JavaScript, and Vite emits them
  with hashed names (none inlined, which the CSP would refuse). `npm run build`
  now fails if any `url()` in the built CSS points at a file that is not there,
  and nginx answers a missing `/assets/` file with a 404 instead of the app's
  `index.html` (#891).
