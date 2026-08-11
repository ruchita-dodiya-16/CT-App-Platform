// Runtime environment — loaded by index.html before the app bundle.
//
// In Docker (local / dev / prod): this file is OVERWRITTEN at container
// startup by docker-entrypoint.sh which writes the real environment values.
//
// During `npm run dev` (Vite dev server): Vite serves this static file as-is.
// window._env_ remains an empty object and src/runtime-env.js falls through
// to import.meta.env, which Vite populates from your .env file.
window._env_ = {};
