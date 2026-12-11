import React from "react";
import { createRoot } from "react-dom/client";
async function mount() {
  const { default: App } = import.meta.env.VITE_DASHBOARD_BACKEND === 'fastapi'
    ? await import('./FastAPIWorkspace.jsx')
    : import.meta.env.VITE_DASHBOARD_BACKEND === 'express'
      ? await import('./ExpressWorkspace.jsx')
      : await import('./main.jsx');
  createRoot(document.getElementById("root")).render(<App />);
}
mount();
