let decisionInProgress = false;

function showDecisionStatus(item, message, isError) {
  const status = item.querySelector("[data-decision-status]");
  if (!status) {
    return;
  }
  status.textContent = message;
  status.dataset.error = isError ? "true" : "false";
  status.hidden = false;
}

async function requestDecisionDraft(reasonUrl, decision, reasonHint) {
  const csrfInput = document.querySelector("[name=csrfmiddlewaretoken]");
  if (!csrfInput) {
    throw new Error("Không tìm thấy mã bảo mật để gửi quyết định.");
  }

  const response = await fetch(reasonUrl, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrfInput.value,
    },
    body: JSON.stringify({
      decision,
      reason: reasonHint,
    }),
  });

  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("Máy chủ không trả về nội dung nháp hợp lệ.");
  }
  if (!response.ok) {
    const message = result.error && result.error.message;
    throw new Error(message || `Không thể tạo nháp (${response.status}).`);
  }
  if (typeof result.draft_reason !== "string" || !result.draft_reason.trim()) {
    throw new Error("AI không trả về nội dung lý do.");
  }
  return result.draft_reason.trim();
}

document.querySelectorAll(".booking-decision-open").forEach((button) => {
  button.addEventListener("click", async () => {
    if (decisionInProgress) {
      return;
    }

    const item = button.closest(".room-booking-item");
    const originalText = button.textContent;
    decisionInProgress = true;
    button.disabled = true;
    button.textContent = "Đang tạo nháp...";
    showDecisionStatus(item, "AI đang soạn phản hồi trước khi gửi quyết định...", false);

    try {
      const reason = await requestDecisionDraft(
        button.dataset.reasonUrl,
        button.dataset.decision,
        "",
      );
      const form = document.createElement("form");
      form.method = "post";
      form.action = button.dataset.action;

      const csrfInput = document.querySelector("[name=csrfmiddlewaretoken]");
      [
        ["csrfmiddlewaretoken", csrfInput.value],
        ["decision", button.dataset.decision],
        ["reason", reason],
      ].forEach(([name, value]) => {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        form.appendChild(input);
      });

      document.body.appendChild(form);
      form.submit();
    } catch (error) {
      console.error("Decision reason draft failed:", error);
      showDecisionStatus(
        item,
        error.message || "Không thể tạo nháp lúc này; quyết định chưa được gửi.",
        true,
      );
      button.disabled = false;
      button.textContent = originalText;
      decisionInProgress = false;
    }
  });
});

document.querySelectorAll(".management-waitlist-decision-form").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (decisionInProgress) {
      return;
    }

    const item = form.closest(".room-booking-item");
    const button = form.querySelector("button[type=submit]");
    const originalText = button.textContent;
    const decision = form.querySelector("[name=decision]").value;
    const reasonInput = form.querySelector("[name=reason]");
    const reasonHint = form.querySelector("[name=reason_hint]");

    decisionInProgress = true;
    button.disabled = true;
    button.textContent = "Đang tạo nháp...";
    showDecisionStatus(item, "AI đang soạn phản hồi trước khi gửi quyết định...", false);

    try {
      reasonInput.value = await requestDecisionDraft(
        form.dataset.reasonUrl,
        decision,
        reasonHint ? reasonHint.value.trim() : "",
      );
      form.submit();
    } catch (error) {
      console.error("Waitlist decision reason draft failed:", error);
      showDecisionStatus(
        item,
        error.message || "Không thể tạo nháp lúc này; quyết định chưa được gửi.",
        true,
      );
      button.disabled = false;
      button.textContent = originalText;
      decisionInProgress = false;
    }
  });
});
