import { getAuth, onAuthStateChanged } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";
import {
  collection,
  getFirestore,
  limit,
  onSnapshot,
  orderBy,
  query,
  where,
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-firestore.js";
import { getFirebaseApp } from "./firebase-app.js";

const root = document.querySelector("#firebase-notifications");
const configElement = document.querySelector("#firebase-web-config");

if (root && configElement) {
  const app = getFirebaseApp(JSON.parse(configElement.textContent));
  const auth = getAuth(app);
  const db = getFirestore(app);
  const toggle = root.querySelector("#notification-toggle");
  const panel = root.querySelector("#notification-panel");
  const count = root.querySelector("#notification-count");
  const state = root.querySelector("#notification-state");
  const list = root.querySelector("#notification-list");
  const requestIndicator = document.querySelector("#booking-request-indicator");
  const isBookingSchedule =
    new URLSearchParams(window.location.search).get("section") === "bookings";
  let unsubscribe = null;
  let unsubscribeRequests = null;

  function markNotificationsRead(type) {
    const csrfCookie = document.cookie
      .split("; ")
      .find((row) => row.startsWith("csrftoken="));
    return fetch(root.dataset.markReadUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "",
      },
      body: JSON.stringify(type ? { type } : {}),
    }).then((response) => {
      if (!response.ok) throw new Error(`Mark notifications read failed: ${response.status}`);
    });
  }

  toggle.addEventListener("click", () => {
    const isExpanded = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", String(!isExpanded));
    panel.hidden = isExpanded;
    if (isExpanded === false) {
      count.textContent = "";
      count.hidden = true;
      markNotificationsRead().catch((error) => {
        console.error("Mark notifications read failed:", error);
      });
    }
  });

  function renderNotifications(notifications) {
    list.replaceChildren();
    const unreadCount = notifications.filter((notification) => !notification.read).length;
    count.textContent = unreadCount ? String(unreadCount) : "";
    count.hidden = unreadCount === 0;
    if (!notifications.length) {
      state.textContent = "Chưa có thông báo.";
      return;
    }
    state.textContent = "Thông báo mới nhất";
    notifications.forEach((notification) => {
      const item = document.createElement("li");
      item.className = notification.read ? "notification-item" : "notification-item notification-unread";
      if (["BOOKING_REQUEST", "WAITLIST_REQUEST"].includes(notification.type)) {
        const link = document.createElement("a");
        link.href = root.dataset.bookingRequestsUrl;
        link.textContent = notification.message || "Có yêu cầu đặt phòng mới đang chờ duyệt.";
        item.append(link);
      } else {
        item.textContent = notification.message || "Trạng thái đặt phòng đã được cập nhật.";
      }
      list.append(item);
    });
  }

  onAuthStateChanged(auth, (user) => {
    if (unsubscribe) unsubscribe();
    if (unsubscribeRequests) unsubscribeRequests();
    if (!user || user.uid !== root.dataset.userUid) {
      state.textContent = "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại để xem thông báo.";
      list.replaceChildren();
      if (requestIndicator) requestIndicator.hidden = true;
      return;
    }
    const userNotifications = collection(db, "users", user.uid, "notifications");
    const notificationsQuery = query(
      userNotifications,
      orderBy("created_at", "desc"),
      limit(10),
    );
    state.textContent = "Đang tải thông báo...";
    unsubscribe = onSnapshot(
      notificationsQuery,
      (snapshot) => renderNotifications(snapshot.docs.map((document) => document.data())),
      (error) => {
        console.error("Notification listener failed:", error);
        state.textContent = "Không thể tải thông báo lúc này. Vui lòng thử lại sau.";
      },
    );

    if (requestIndicator) {
      let receivedInitialRequestSnapshot = false;
      unsubscribeRequests = onSnapshot(
        query(
          userNotifications,
          where("type", "in", ["BOOKING_REQUEST", "WAITLIST_REQUEST"]),
        ),
        (snapshot) => {
          const hasNewRequest =
            receivedInitialRequestSnapshot &&
            snapshot.docChanges().some((change) => change.type === "added");
          receivedInitialRequestSnapshot = true;
          requestIndicator.hidden = !snapshot.docs.some(
            (document) => document.data().read === false,
          );
          if (hasNewRequest && isBookingSchedule) window.location.reload();
        },
        (error) => {
          console.error("Booking request listener failed:", error);
        },
      );
    }
  });
}
