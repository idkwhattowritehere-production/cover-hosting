(() => {
  "use strict";

  const appbar = document.getElementById("appbar");
  const themeToggle = document.getElementById("theme-toggle");
  const themeIcon = document.getElementById("theme-icon");
  const snackbarHost = document.getElementById("snackbars");

  const applyScrollBehavior = (() => {
    let attached = false;
    return () => {
      if (attached || !appbar || !window.m3e || typeof window.m3e.attachTopAppBarScroll !== "function") {
        return;
      }
      window.m3e.attachTopAppBarScroll(appbar, { behavior: "exit-until-collapsed" });
      attached = true;
    };
  })();

  applyScrollBehavior();
  if (!appbar || !window.m3e || typeof window.m3e.attachTopAppBarScroll !== "function") {
    const poll = setInterval(() => {
      applyScrollBehavior();
      if (window.m3e && typeof window.m3e.attachTopAppBarScroll === "function") {
        clearInterval(poll);
      }
    }, 100);
    setTimeout(() => clearInterval(poll), 5000);
  }

  if (themeToggle && themeIcon) {
    const setIcon = (theme) => {
      const name = theme === "dark" ? "light_mode" : "dark_mode";
      if (themeIcon.tagName === "M3E-ICON") {
        themeIcon.setAttribute("name", name);
      } else {
        themeIcon.textContent = name;
      }
    };
    setIcon(document.documentElement.dataset.theme);
    themeToggle.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("cr-theme", next);
      setIcon(next);
    });
  }

  window.crSnack = async (message) => {
    if (snackbarHost && typeof snackbarHost.showSnackbar === "function") {
      snackbarHost.showSnackbar({ message, duration: "short" });
    }
  };

  document.querySelectorAll("[data-code] .cr-copy").forEach((button) => {
    button.addEventListener("click", async () => {
      const block = button.closest("[data-code]");
      const code = block ? block.querySelector("pre code") : null;
      if (!code) return;
      try {
        await navigator.clipboard.writeText(code.textContent.trimEnd());
        window.crSnack("Copied to clipboard");
      } catch {
        window.crSnack("Could not copy to clipboard");
      }
    });
  });
})();
