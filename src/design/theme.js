/* Copyright (c) 2026 VirtRigaud Creators
   SPDX-License-Identifier: Apache-2.0 */

/* Runs in the head, before the first paint. An explicit choice wins over the system setting. */
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  try {
    const saved = localStorage.getItem("vr-theme");
    if (saved === "light" || saved === "dark") root.dataset.theme = saved;
  } catch { /* Storage can be blocked. The system setting still applies. */ }

  const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : system.matches);
  const label = () => {
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.textContent = isDark() ? "Light theme" : "Dark theme";
    }
  };

  document.addEventListener("click", (event) => {
    if (!event.target.closest("[data-theme-toggle]")) return;
    root.dataset.theme = isDark() ? "light" : "dark";
    try { localStorage.setItem("vr-theme", root.dataset.theme); } catch { /* As above. */ }
    label();
  });
  system.addEventListener("change", label);
  document.addEventListener("DOMContentLoaded", label);

  /* The drawer and the search use Material's checkboxes. Labels do not open from the keyboard by themselves. */
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const opener = event.target.closest("label[role=button]");
    if (!opener) return;
    event.preventDefault();
    opener.click();
  });
})();
