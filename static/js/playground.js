(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const tokenField = $("pg-token");
  const createBtn = $("pg-create");
  const terminateBtn = $("pg-terminate");
  const pickBtn = $("pg-pick");
  const fileInput = $("pg-file");
  const filenameLabel = $("pg-filename");
  const ttlSlider = $("pg-ttl");
  const ttlValue = $("pg-ttl-value");
  const uploadBtn = $("pg-upload");
  const fetchBtn = $("pg-fetch");
  const progress = $("pg-progress");
  const resultCard = $("pg-result");
  const preview = $("pg-preview");
  const urlLink = $("pg-url");
  const metaLine = $("pg-meta");
  const emptyLine = $("pg-empty");
  const copyBtn = $("pg-copy");
  const deleteBtn = $("pg-delete");
  const jsonPre = $("pg-json");

  let token = "";
  let coverId = "";
  let coverUrl = "";
  let file = null;

  const setJson = (label, payload) => {
    jsonPre.textContent = "";
    const code = document.createElement("code");
    code.textContent = `${label}\n\n${JSON.stringify(payload, null, 2)}`;
    jsonPre.appendChild(code);
  };

  const busy = async (work) => {
    progress.hidden = false;
    try {
      return await work();
    } catch (err) {
      window.crSnack(`Network error: ${err.message}`);
      return null;
    } finally {
      progress.hidden = true;
    }
  };

  const api = async (path, options) => {
    const response = await fetch(path, options);
    let payload = null;
    const text = await response.text();
    try {
      payload = text ? JSON.parse(text) : null;
    } catch {
      payload = text;
    }
    return { response, payload };
  };

  const requireToken = () => {
    if (!token) {
      window.crSnack("Create a session first");
      return false;
    }
    return true;
  };

  const resetCoverUi = () => {
    resultCard.hidden = true;
    emptyLine.hidden = false;
    coverId = "";
    coverUrl = "";
    fetchBtn.disabled = true;
    deleteBtn.disabled = true;
  };

  const refreshButtons = () => {
    pickBtn.disabled = !token;
    uploadBtn.disabled = !token || !file;
  };

  createBtn.addEventListener("click", () =>
    busy(async () => {
      const { response, payload } = await api("/api/sessions", { method: "POST" });
      setJson("POST /api/sessions", payload);
      if (response.status === 201) {
        token = payload.token;
        tokenField.value = token;
        resetCoverUi();
        refreshButtons();
        window.crSnack("Session created");
      } else {
        window.crSnack(`Could not create a session (${response.status})`);
      }
    })
  );

  terminateBtn.addEventListener("click", () =>
    busy(async () => {
      if (!requireToken()) return null;
      const { response, payload } = await api("/api/sessions", {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      setJson("DELETE /api/sessions", payload ?? { status: response.status });
      if (response.status === 204) {
        token = "";
        tokenField.value = "";
        resetCoverUi();
        refreshButtons();
        window.crSnack("Session terminated, covers deleted");
      } else {
        window.crSnack(`Terminate failed (${response.status})`);
      }
      return null;
    })
  );

  pickBtn.addEventListener("click", () => fileInput.click());

  fileInput.addEventListener("change", () => {
    file = fileInput.files && fileInput.files[0] ? fileInput.files[0] : null;
    filenameLabel.textContent = file ? `${file.name} (${Math.ceil(file.size / 1024)} kB)` : "No file selected";
    refreshButtons();
  });

  const readSlider = () => {
    const raw = typeof ttlSlider.value === "number" ? ttlSlider.value : Number(ttlSlider.value ?? ttlSlider.getAttribute("value"));
    return Number.isFinite(raw) && raw > 0 ? raw : 300;
  };

  const showSlider = () => {
    ttlValue.textContent = String(readSlider());
  };
  showSlider();
  ttlSlider.addEventListener("input", showSlider);
  ttlSlider.addEventListener("change", showSlider);

  uploadBtn.addEventListener("click", () =>
    busy(async () => {
      if (!requireToken() || !file) return null;
      const form = new FormData();
      form.append("file", file, file.name);
      form.append("ttl", String(readSlider()));
      const { response, payload } = await api("/api/covers", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      setJson("POST /api/covers", payload);
      if (response.status === 201) {
        coverId = payload.cover_id;
        coverUrl = new URL(payload.url, window.location.origin).toString();
        urlLink.href = coverUrl;
        urlLink.textContent = payload.url;
        metaLine.textContent =
          `TTL ${payload.ttl_seconds} s · expires ${payload.expires_at} · ` +
          `${payload.width}×${payload.height} · ${payload.media_type} · ${payload.size_bytes} bytes`;
        preview.src = coverUrl;
        resultCard.hidden = false;
        emptyLine.hidden = true;
        fetchBtn.disabled = false;
        deleteBtn.disabled = false;
        window.crSnack("Cover uploaded");
      } else {
        const detail = payload && payload.detail ? payload.detail : response.status;
        window.crSnack(`Upload failed: ${detail}`);
      }
      return null;
    })
  );

  fetchBtn.addEventListener("click", () =>
    busy(async () => {
      if (!coverUrl) return null;
      const { response, payload } = await api(coverUrl);
      setJson(`GET ${new URL(coverUrl).pathname}`, payload ?? "(binary image data)");
      if (response.ok) {
        preview.src = `${coverUrl}?t=${Date.now()}`;
        window.crSnack("Cover fetched");
      } else {
        resetCoverUi();
        window.crSnack("Cover not found or expired (404)");
      }
      return null;
    })
  );

  deleteBtn.addEventListener("click", () =>
    busy(async () => {
      if (!coverId || !requireToken()) return null;
      const { response, payload } = await api(`/api/covers/${coverId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      setJson(`DELETE /api/covers/${coverId}`, payload ?? { status: response.status });
      if (response.status === 204) {
        resetCoverUi();
        window.crSnack("Cover deleted");
      } else {
        window.crSnack(`Delete failed (${response.status})`);
      }
      return null;
    })
  );

  copyBtn.addEventListener("click", async () => {
    if (!coverUrl) {
      window.crSnack("Nothing to copy yet");
      return;
    }
    try {
      await navigator.clipboard.writeText(coverUrl);
      window.crSnack("Cover URL copied");
    } catch {
      window.crSnack("Could not copy the URL");
    }
  });

  refreshButtons();
})();
