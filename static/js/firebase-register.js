import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import {
  getAuth,
  createUserWithEmailAndPassword,
  updateProfile,
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";

const form = document.querySelector("#firebase-register-form");
const configElement = document.querySelector("#firebase-web-config");

if (form && configElement) {
  const firebaseConfig = JSON.parse(configElement.textContent);
  const auth = getAuth(initializeApp(firebaseConfig));
  const submitButton = document.querySelector("#firebase-register-submit");
  const errorElement = document.querySelector("#firebase-register-error");

  const friendlyError = (error) => {
    const messages = {
      "auth/email-already-in-use": "Email này đã được sử dụng.",
      "auth/invalid-email": "Email không hợp lệ.",
      "auth/weak-password": "Mật khẩu phải có ít nhất 6 ký tự.",
      "auth/operation-not-allowed": "Firebase chưa bật đăng ký bằng Email/Password.",
    };
    return messages[error.code] || error.message || "Không thể tạo tài khoản.";
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorElement.hidden = true;

    const fullName = form.elements.full_name.value.trim();
    const email = form.elements.email.value.trim();
    const password = form.elements.password.value;
    const confirmPassword = form.elements.confirm_password.value;

    if (fullName.length < 2) {
      errorElement.textContent = "Họ và tên phải có ít nhất 2 ký tự.";
      errorElement.hidden = false;
      return;
    }
    if (password.length < 6) {
      errorElement.textContent = "Mật khẩu phải có ít nhất 6 ký tự.";
      errorElement.hidden = false;
      return;
    }
    if (password !== confirmPassword) {
      errorElement.textContent = "Mật khẩu nhập lại không khớp.";
      errorElement.hidden = false;
      return;
    }

    submitButton.disabled = true;
    try {
      const credential = await createUserWithEmailAndPassword(auth, email, password);
      await updateProfile(credential.user, { displayName: fullName });
      const idToken = await credential.user.getIdToken();
      const response = await fetch(form.dataset.registrationUrl, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${idToken}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ full_name: fullName, email }),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error?.message || "Không thể hoàn tất đăng ký.");
      }
      window.location.assign(result.redirect_url);
    } catch (error) {
      errorElement.textContent = friendlyError(error);
      errorElement.hidden = false;
    } finally {
      submitButton.disabled = false;
    }
  });
}
