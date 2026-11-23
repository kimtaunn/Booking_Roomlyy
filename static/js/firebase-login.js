import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import {
  getAuth,
  signInWithEmailAndPassword,
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";

const form = document.querySelector("#firebase-login-form");
const configElement = document.querySelector("#firebase-web-config");

if (form && configElement) {
  const firebaseConfig = JSON.parse(configElement.textContent);
  const auth = getAuth(initializeApp(firebaseConfig));
  const submitButton = document.querySelector("#firebase-login-submit");
  const errorElement = document.querySelector("#firebase-login-error");

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorElement.hidden = true;
    submitButton.disabled = true;

    try {
      const email = form.elements.email.value.trim();
      const password = form.elements.password.value;
      const credential = await signInWithEmailAndPassword(auth, email, password);
      const idToken = await credential.user.getIdToken();
      const next = form.elements.next?.value || "/";
      const response = await fetch(form.dataset.sessionUrl, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${idToken}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ next }),
      });
      const result = await response.json();

      if (!response.ok) {
        throw new Error(result.error?.message || "Không thể đăng nhập vào Roomly.");
      }

      window.location.assign(result.redirect_url);
    } catch (error) {
      errorElement.textContent = error.message || "Đăng nhập thất bại.";
      errorElement.hidden = false;
    } finally {
      submitButton.disabled = false;
    }
  });
}
