(() => {
  const page = document.querySelector(".assistant-page");
  const form = document.querySelector("#assistant-form");
  const questionInput = document.querySelector("#assistant-question");
  const searchInput = document.querySelector("#web-search");
  const submitButton = document.querySelector("#assistant-submit");
  const messages = document.querySelector("#assistant-messages");

  if (!page || !form || !questionInput || !searchInput || !submitButton || !messages) {
    return;
  }

  const appendMessage = (role, text, citations = []) => {
    const article = document.createElement("article");
    article.className = `chat-message ${role}-message`;

    const avatar = document.createElement("span");
    avatar.className = "chat-avatar";
    avatar.textContent = role === "assistant" ? "R" : "B";

    const content = document.createElement("div");
    content.className = "chat-content";

    const name = document.createElement("strong");
    name.textContent = role === "assistant" ? "Roomly AI" : "Bạn";

    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    content.append(name, paragraph);

    if (citations.length) {
      const sourceList = document.createElement("div");
      sourceList.className = "citation-list";
      const label = document.createElement("strong");
      label.textContent = "Nguồn tham khảo";
      sourceList.append(label);

      citations.forEach((citation, index) => {
        try {
          const url = new URL(citation.url);
          if (url.protocol !== "https:" && url.protocol !== "http:") return;
          const link = document.createElement("a");
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = `${citation.title || "Nguồn"} ${index + 1}`;
          sourceList.append(link);
        } catch {
          return;
        }
      });
      content.append(sourceList);
    }

    article.append(avatar, content);
    messages.append(article);
    messages.scrollTop = messages.scrollHeight;
    return article;
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = questionInput.value.trim();
    if (!question) return;

    appendMessage("user", question);
    questionInput.value = "";
    submitButton.disabled = true;
    const loadingMessage = appendMessage("assistant", "Đang xử lý câu hỏi...");

    try {
      const csrfToken = form.querySelector("[name=csrfmiddlewaretoken]").value;
      const response = await fetch(page.dataset.apiUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          question,
          web_search: searchInput.checked,
        }),
      });
      const result = await response.json();
      loadingMessage.remove();
      if (!response.ok) {
        appendMessage("assistant", result.error?.message || "Không thể xử lý yêu cầu.");
        return;
      }
      appendMessage("assistant", result.answer, result.citations);
    } catch {
      loadingMessage.remove();
      appendMessage("assistant", "Không thể kết nối máy chủ. Vui lòng thử lại.");
    } finally {
      submitButton.disabled = false;
      questionInput.focus();
    }
  });
})();
