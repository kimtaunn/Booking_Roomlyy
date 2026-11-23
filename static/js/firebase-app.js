import {
  getApp,
  getApps,
  initializeApp,
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";

export function getFirebaseApp(config) {
  return getApps().length ? getApp() : initializeApp(config);
}
