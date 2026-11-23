import { getAuth, onAuthStateChanged } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";
import {
  collection,
  getFirestore,
  onSnapshot,
  query,
  Timestamp,
  where,
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-firestore.js";
import { getFirebaseApp } from "./firebase-app.js";

const root = document.querySelector("#realtime-calendar");
const configElement = document.querySelector("#calendar-firebase-config");

if (root && configElement) {
  const firebaseConfig = JSON.parse(configElement.textContent);
  const app = getFirebaseApp(firebaseConfig);
  const auth = getAuth(app);
  const db = getFirestore(app);
  const statusElement = root.querySelector("#calendar-status");
  const eventList = root.querySelector("#calendar-events");
  const roomFilter = root.querySelector("#calendar-room");
  const weekLabel = root.querySelector("#calendar-week-label");
  let weekStart = startOfWeek(new Date());
  let unsubscribe = null;
  let subscriptionVersion = 0;
  let authenticated = false;

  function startOfWeek(date) {
    const monday = new Date(date);
    monday.setHours(0, 0, 0, 0);
    monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    return monday;
  }

  function shiftWeek(offset) {
    weekStart.setDate(weekStart.getDate() + 7 * offset);
    subscribeToWeek();
  }

  function formatDate(date, options) {
    return new Intl.DateTimeFormat("vi-VN", options).format(date);
  }

  function formatDayMonth(date) {
    const day = String(date.getDate()).padStart(2, "0");
    const month = String(date.getMonth() + 1).padStart(2, "0");
    return `${day}/${month}`;
  }

  function renderEvents(events) {
    eventList.replaceChildren();
    if (!events.length) {
      const empty = document.createElement("p");
      empty.className = "calendar-empty";
      empty.textContent = "Chưa có lịch được duyệt trong tuần này.";
      eventList.append(empty);
      return;
    }

    events.forEach((event) => {
      const row = document.createElement("article");
      row.className = "calendar-event";
      const time = document.createElement("time");
      time.className = "calendar-event-time";
      const startTime = event.start_time.toDate();
      const endTime = event.end_time.toDate();
      const sameDay =
        startTime.getFullYear() === endTime.getFullYear() &&
        startTime.getMonth() === endTime.getMonth() &&
        startTime.getDate() === endTime.getDate();
      const endLabel = sameDay
        ? formatDate(endTime, { hour: "2-digit", minute: "2-digit" })
        : `${formatDate(endTime, {
            day: "2-digit",
            month: "2-digit",
            year: "numeric",
          })} ${formatDate(endTime, {
            hour: "2-digit",
            minute: "2-digit",
          })}`;
      time.dateTime = startTime.toISOString();
      time.textContent = `${formatDate(startTime, {
        weekday: "short",
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })} – ${endLabel}`;
      const details = document.createElement("div");
      details.className = "calendar-event-details";
      const room = document.createElement("strong");
      room.textContent = event.room_name || event.room_id || "Phòng";
      const attendees = document.createElement("span");
      attendees.textContent = `${event.attendee_count || 0} người`;
      details.append(room, attendees);
      row.append(time, details);
      eventList.append(row);
    });
  }

  function subscribeToWeek() {
    if (!authenticated) return;
    const currentSubscriptionVersion = ++subscriptionVersion;
    if (unsubscribe) {
      unsubscribe();
      unsubscribe = null;
    }

    const weekStartTime = weekStart.getTime();
    const weekEnd = new Date(weekStartTime);
    weekEnd.setDate(weekEnd.getDate() + 7);
    const weekEndTime = weekEnd.getTime();
    const weekEndDate = new Date(weekEnd.getTime() - 1);
    weekLabel.textContent = `${formatDayMonth(weekStart)} – ${formatDayMonth(weekEndDate)}/${weekEndDate.getFullYear()}`;
    statusElement.textContent = "Đang đồng bộ lịch...";
    eventList.replaceChildren();
    const filters = [
      where("start_time", "<", Timestamp.fromDate(new Date(weekEndTime))),
      where("end_time", ">", Timestamp.fromDate(new Date(weekStartTime))),
    ];
    if (roomFilter.value) filters.push(where("room_id", "==", roomFilter.value));
    const eventsQuery = query(collection(db, "calendar_events"), ...filters);
    unsubscribe = onSnapshot(
      eventsQuery,
      (snapshot) => {
        if (currentSubscriptionVersion !== subscriptionVersion) return;
        const events = snapshot.docs
          .map((document) => document.data())
          .filter((event) => {
            const startTime = event.start_time?.toMillis?.();
            const endTime = event.end_time?.toMillis?.();
            return (
              Number.isFinite(startTime) &&
              Number.isFinite(endTime) &&
              startTime < weekEndTime &&
              endTime > weekStartTime
            );
          })
          .sort((left, right) => left.start_time.toMillis() - right.start_time.toMillis());
        renderEvents(events);
        statusElement.textContent = "Lịch đã được đồng bộ trực tiếp.";
      },
      (error) => {
        if (currentSubscriptionVersion !== subscriptionVersion) return;
        console.error("Calendar listener failed:", error);
        statusElement.textContent = "Không thể tải lịch lúc này. Vui lòng thử lại sau.";
      },
    );
  }

  root.querySelector("#calendar-previous").addEventListener("click", () => shiftWeek(-1));
  root.querySelector("#calendar-next").addEventListener("click", () => shiftWeek(1));
  roomFilter.addEventListener("change", subscribeToWeek);
  onAuthStateChanged(auth, (user) => {
    authenticated = Boolean(user);
    if (!user) {
      subscriptionVersion += 1;
      statusElement.textContent = "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";
      if (unsubscribe) {
        unsubscribe();
        unsubscribe = null;
      }
      return;
    }
    subscribeToWeek();
  });
}
