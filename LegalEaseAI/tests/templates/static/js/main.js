// LegalEase AI - Frontend interactivity

document.addEventListener("DOMContentLoaded", () => {
  initPasswordToggles();
  initUploadZone();
  initDashboardSearch();
  initDocumentChat();
  initCopyButtons();
  initDictionaryFilter();
});

// 0. Show/hide password toggle on Login and Register forms
function initPasswordToggles() {
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const selector = btn.getAttribute("data-toggle-password");
      const input = selector ? document.querySelector(selector) : null;
      if (!input) return;

      const isPassword = input.type === "password";
      input.type = isPassword ? "text" : "password";
      btn.setAttribute("aria-label", isPassword ? "Hide password" : "Show password");
      const icon = btn.querySelector("i");
      if (icon) {
        icon.className = isPassword ? "bi bi-eye-slash" : "bi bi-eye";
      }
    });
  });
}

// 1. Drag-and-drop & file selection on the Dashboard upload form
function initUploadZone() {
  const dropZone = document.getElementById("uploadZone");
  const fileInput = document.getElementById("documentFile");
  const fileLabel = document.getElementById("selectedFileName");
  const uploadForm = document.getElementById("uploadForm");
  const uploadBtn = document.getElementById("uploadSubmitBtn");
  const uploadStatus = document.getElementById("uploadStatus");

  if (!dropZone || !fileInput) return;

  const allowedExtensions = [".pdf", ".docx", ".txt"];
  const maxBytes = 10 * 1024 * 1024; // 10 MB
  const originalBtnHtml = uploadBtn ? uploadBtn.innerHTML : "";

  // Reset button state if restored via browser back/forward cache
  window.addEventListener("pageshow", () => {
    if (uploadBtn) {
      uploadBtn.disabled = false;
      uploadBtn.innerHTML = originalBtnHtml;
    }
    if (uploadStatus) {
      uploadStatus.classList.add("d-none");
    }
  });

  function updateFileDisplay(file) {
    if (!file) {
      fileLabel.textContent = "No file selected";
      fileLabel.className = "small text-muted mt-2";
      return false;
    }

    const lowerName = file.name.toLowerCase();
    const isValidExt = allowedExtensions.some((ext) => lowerName.endsWith(ext));

    if (!isValidExt) {
      fileLabel.textContent = "Invalid file type. Please choose a .pdf, .docx, or .txt file.";
      fileLabel.className = "small text-danger fw-semibold mt-2";
      fileInput.value = "";
      return false;
    }

    if (file.size > maxBytes) {
      fileLabel.textContent = "File is too large. Maximum allowed size is 10 MB.";
      fileLabel.className = "small text-danger fw-semibold mt-2";
      fileInput.value = "";
      return false;
    }

    const sizeKb = (file.size / 1024).toFixed(1);
    fileLabel.textContent = `Selected: ${file.name} (${sizeKb} KB)`;
    fileLabel.className = "small text-success fw-semibold mt-2";
    return true;
  }

  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
  });

  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("drag-over");
  });

  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-over");
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      fileInput.files = e.dataTransfer.files;
      updateFileDisplay(e.dataTransfer.files[0]);
    }
  });

  fileInput.addEventListener("change", () => {
    updateFileDisplay(fileInput.files[0]);
  });

  if (uploadForm && uploadBtn) {
    uploadForm.addEventListener("submit", (e) => {
      if (!fileInput.files || fileInput.files.length === 0) {
        e.preventDefault();
        fileLabel.textContent = "Please select a PDF, DOCX, or TXT document first.";
        fileLabel.className = "small text-danger fw-semibold mt-2";
        return;
      }

      uploadBtn.disabled = true;
      uploadBtn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Analyzing &amp; Indexing...';
      if (uploadStatus) {
        uploadStatus.classList.remove("d-none");
      }
    });
  }
}

// 2. Client-side search filter for Dashboard document history
function initDashboardSearch() {
  const searchInput = document.getElementById("historySearch");
  const rows = document.querySelectorAll("#documentHistoryBody tr[data-doc-row]");
  const emptyFilterMsg = document.getElementById("historyNoMatch");

  if (!searchInput || rows.length === 0) return;

  searchInput.addEventListener("input", () => {
    const query = searchInput.value.trim().toLowerCase();
    let visibleCount = 0;

    rows.forEach((row) => {
      const text = row.getAttribute("data-search-text") || "";
      const match = text.includes(query);
      row.classList.toggle("d-none", !match);
      if (match) visibleCount += 1;
    });

    if (emptyFilterMsg) {
      emptyFilterMsg.classList.toggle("d-none", visibleCount > 0);
    }
  });
}

// 3. RAG AI Chatbot on the Document Analysis page
function initDocumentChat() {
  const chatForm = document.getElementById("chatForm");
  const chatInput = document.getElementById("chatInput");
  const chatMessages = document.getElementById("chatMessages");
  const chatSendBtn = document.getElementById("chatSendBtn");
  const clearChatBtn = document.getElementById("clearChatBtn");

  if (!chatForm || !chatInput || !chatMessages) return;

  const docId = chatForm.getAttribute("data-doc-id");
  let isSending = false;

  function scrollToBottom() {
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }

  function buildSourcesDetails(sources) {
    if (!Array.isArray(sources) || sources.length === 0) return null;

    const details = document.createElement("details");
    details.className = "chat-sources mt-2";

    const summary = document.createElement("summary");
    summary.innerHTML = `<i class="bi bi-journal-text me-1"></i>${sources.length} source citation${sources.length === 1 ? "" : "s"}`;
    details.appendChild(summary);

    const list = document.createElement("div");
    list.className = "mt-2 d-flex flex-column gap-2";

    sources.forEach((src) => {
      const chip = document.createElement("div");
      chip.className = "source-chip";

      const header = document.createElement("div");
      header.className = "d-flex justify-content-between align-items-center fw-semibold gap-2";

      const labelParts = [`Chunk #${(src.chunk_index || 0) + 1}`];
      if (src.page_number) labelParts.push(`Page ${src.page_number}`);
      if (src.section_title) labelParts.push(src.section_title);

      const titleSpan = document.createElement("span");
      titleSpan.textContent = labelParts.join(" · ");

      const scoreBadge = document.createElement("span");
      scoreBadge.className = "badge bg-primary-subtle text-primary";
      scoreBadge.textContent = `${Math.round((src.score || 0) * 100)}%`;

      header.appendChild(titleSpan);
      header.appendChild(scoreBadge);
      chip.appendChild(header);

      if (src.snippet) {
        const snippetDiv = document.createElement("div");
        snippetDiv.className = "text-muted mt-1";
        snippetDiv.textContent = src.snippet;
        chip.appendChild(snippetDiv);
      }

      list.appendChild(chip);
    });

    details.appendChild(list);
    return details;
  }

  function appendBubble(role, text, sources = []) {
    const placeholder = document.getElementById("chatEmptyState");
    if (placeholder) placeholder.remove();

    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${role}`;

    const textDiv = document.createElement("div");
    textDiv.className = "chat-text";
    textDiv.textContent = text;
    bubble.appendChild(textDiv);

    if (role === "assistant" && sources && sources.length > 0) {
      const srcEl = buildSourcesDetails(sources);
      if (srcEl) bubble.appendChild(srcEl);
    }

    chatMessages.appendChild(bubble);
    scrollToBottom();
    return bubble;
  }

  async function sendQuestion(rawQuestion) {
    const question = (rawQuestion || "").trim();
    if (!question || isSending) return;

    isSending = true;
    appendBubble("user", question);
    chatInput.value = "";
    chatInput.disabled = true;
    chatSendBtn.disabled = true;

    const thinkingBubble = appendBubble("assistant", "Searching document chunks and preparing answer...");

    try {
      const response = await fetch(`/api/chat/${docId}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ question }),
      });

      const contentType = response.headers.get("content-type") || "";
      const data = contentType.includes("application/json") ? await response.json() : {};

      if (response.status === 401) {
        thinkingBubble.className = "chat-bubble error";
        thinkingBubble.querySelector(".chat-text").textContent =
          data.error || "Your session has expired. Please refresh the page and log in again.";
      } else if (!response.ok || data.error) {
        thinkingBubble.className = "chat-bubble error";
        thinkingBubble.querySelector(".chat-text").textContent =
          data.error || "Sorry, something went wrong while answering your question.";
      } else {
        thinkingBubble.querySelector(".chat-text").textContent = data.answer;
        if (Array.isArray(data.sources) && data.sources.length > 0) {
          const srcEl = buildSourcesDetails(data.sources);
          if (srcEl) thinkingBubble.appendChild(srcEl);
        }
      }
    } catch (err) {
      thinkingBubble.className = "chat-bubble error";
      thinkingBubble.querySelector(".chat-text").textContent =
        "Network error. Please make sure the Flask server is running and try again.";
    } finally {
      isSending = false;
      chatInput.disabled = false;
      chatSendBtn.disabled = false;
      chatInput.focus();
      scrollToBottom();
    }
  }

  // Quick prompt chips submit directly for instant responsiveness
  document.querySelectorAll("[data-quick-question]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = btn.getAttribute("data-quick-question") || "";
      chatInput.value = q;
      sendQuestion(q);
    });
  });

  // Clear chat history button
  if (clearChatBtn) {
    clearChatBtn.addEventListener("click", async () => {
      if (isSending) return;
      if (!confirm("Clear all chat messages for this document?")) return;

      try {
        const res = await fetch(`/api/chat/${docId}/clear`, { method: "POST" });
        if (res.ok) {
          chatMessages.innerHTML =
            '<div id="chatEmptyState" class="text-center text-muted small py-4">' +
            '<i class="bi bi-chat-dots fs-3 d-block mb-2 text-primary opacity-75"></i>' +
            "Chat cleared. Ask a new question below to search this document." +
            "</div>";
        }
      } catch (_err) {
        // Silent fail: keep messages visible
      }
    });
  }

  scrollToBottom();

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendQuestion(chatInput.value);
  });
}

// 4. Copy-to-clipboard buttons on Document Analysis page
function initCopyButtons() {
  document.querySelectorAll("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const selector = btn.getAttribute("data-copy-target");
      const target = selector ? document.querySelector(selector) : null;
      if (!target) return;

      const text = target.textContent || "";
      const originalHtml = btn.innerHTML;
      try {
        await navigator.clipboard.writeText(text);
        btn.innerHTML = '<i class="bi bi-check2 me-1"></i>Copied!';
        btn.classList.replace("btn-outline-secondary", "btn-success");
        setTimeout(() => {
          btn.innerHTML = originalHtml;
          btn.classList.replace("btn-success", "btn-outline-secondary");
        }, 1600);
      } catch (_err) {
        // Clipboard API fallback
        const textarea = document.createElement("textarea");
        textarea.value = text;
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        textarea.remove();
        btn.innerHTML = '<i class="bi bi-check2 me-1"></i>Copied!';
        setTimeout(() => {
          btn.innerHTML = originalHtml;
        }, 1600);
      }
    });
  });
}

// 5. Legal Dictionary live search & category filter
function initDictionaryFilter() {
  const searchInput = document.getElementById("dictSearch");
  const categorySelect = document.getElementById("dictCategory");
  const cards = document.querySelectorAll(".dict-item");
  const countEl = document.getElementById("dictCount");
  const noResultsEl = document.getElementById("dictNoResults");

  if (!searchInput || cards.length === 0) return;

  function filterTerms() {
    const query = searchInput.value.trim().toLowerCase();
    const selectedCategory = categorySelect ? categorySelect.value : "all";
    let shown = 0;

    cards.forEach((card) => {
      const term = (card.getAttribute("data-term") || "").toLowerCase();
      const def = (card.getAttribute("data-definition") || "").toLowerCase();
      const cat = card.getAttribute("data-category") || "";

      const matchesText = term.includes(query) || def.includes(query);
      const matchesCategory = selectedCategory === "all" || cat === selectedCategory;
      const show = matchesText && matchesCategory;

      card.classList.toggle("d-none", !show);
      if (show) shown += 1;
    });

    if (countEl) {
      countEl.textContent = `Showing ${shown} term${shown === 1 ? "" : "s"}`;
    }
    if (noResultsEl) {
      noResultsEl.classList.toggle("d-none", shown > 0);
    }
  }

  searchInput.addEventListener("input", filterTerms);
  if (categorySelect) {
    categorySelect.addEventListener("change", filterTerms);
  }
}
