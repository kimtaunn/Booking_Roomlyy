(() => {
  const toggle = document.querySelector("#ai-corner-toggle");
  const panel = document.querySelector("#ai-corner-panel");
  const close = document.querySelector("#ai-corner-close");
  const form = document.querySelector("#ai-corner-form");
  const input = document.querySelector("#ai-corner-question");
  const messages = document.querySelector("#ai-corner-messages");

  if (!toggle || !panel || !close || !form || !input || !messages) return;

  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle.addEventListener("click", () => setOpen(panel.hidden));
  close.addEventListener("click", () => setOpen(false));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    const questionMessage = document.createElement("p");
    questionMessage.className = "ai-corner-user";
    questionMessage.textContent = question;
    messages.append(questionMessage);
    input.value = "";

    const loading = document.createElement("p");
    loading.className = "ai-corner-loading";
    loading.textContent = "Đang xử lý...";
    messages.append(loading);
    messages.scrollTop = messages.scrollHeight;

    try {
      const csrfToken = form.querySelector("[name=csrfmiddlewaretoken]").value;
      const response = await fetch(form.dataset.apiUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ question, web_search: false }),
      });
      const result = await response.json();
      loading.remove();
      const answer = document.createElement("p");
      answer.textContent =
        response.ok
          ? result.answer
          : result.error?.message || "Không thể xử lý yêu cầu.";
      messages.append(answer);
    } catch {
      loading.remove();
      const answer = document.createElement("p");
      answer.textContent = "Không thể kết nối máy chủ.";
      messages.append(answer);
    }
    messages.scrollTop = messages.scrollHeight;
  });
})();
