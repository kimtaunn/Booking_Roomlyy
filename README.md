# Roomly — Đặt phòng học và phòng Lab

Django cung cấp giao diện web; Firebase Authentication xác thực người dùng và
Cloud Firestore lưu dữ liệu phòng, booking, lịch, danh sách chờ và role. Cơ sở
dữ liệu Django chỉ lưu session và liên kết UID để duy trì session web. Local
dùng SQLite; Render có thể dùng PostgreSQL cho dữ liệu session này.

## Chạy local bằng PowerShell

Mở terminal tại thư mục dự án và chạy:

```powershell
cd C:\Users\tuan1\Python
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py check
```

Nếu đã có môi trường Python hoặc đã cài dependencies, chỉ cần chạy `migrate`,
`check` và khởi động server:

```powershell
python manage.py migrate
python manage.py check
python manage.py runserver 127.0.0.1:8000
```

Mở `http://127.0.0.1:8000/` trong trình duyệt. Server mặc định trả trang
phòng và đăng nhập Firebase. Dừng server bằng `Ctrl+C`.

### Đăng ký tài khoản local

Trên giao diện Roomly, chọn **Đăng ký** ở trang đăng nhập và nhập họ tên,
email cùng mật khẩu có ít nhất 6 ký tự. Mật khẩu được Firebase Authentication
lưu và băm; không lưu mật khẩu trực tiếp trong SQLite hoặc Firestore. Sau khi
tài khoản Firebase được tạo, backend dùng Firebase ID token để tạo liên kết
người dùng Django và tạo hồ sơ `users/{firebase_uid}` trong Firestore.

Tài khoản mới mặc định có role `USER`. Chỉ backend Admin SDK mới được đặt role;
không tin role do form đăng ký gửi lên và không cho phép client ghi trực tiếp
document role. Nếu tài khoản đã có role `APPROVER` hoặc `ADMIN`, đăng ký lại
không ghi đè role hiện có.

Hệ thống kiểm tra:

- Họ tên dài từ 2 đến 80 ký tự.
- Email hợp lệ và phải trùng email trong Firebase ID token.
- Mật khẩu tối thiểu 6 ký tự; hai ô mật khẩu phải khớp.
- Email trùng trong Firebase Authentication bị Firebase từ chối.
- Hồ sơ Firestore/Django phải lưu thành công trước khi tạo phiên đăng nhập.

Để chạy toàn bộ test Django trước hoặc sau khi thay đổi mã nguồn:

```powershell
python manage.py test
```

### Tạo hoặc cập nhật tài khoản quản trị

Đặt các biến môi trường trong terminal, thay giá trị mẫu bằng thông tin riêng:

```powershell
$env:DJANGO_SUPERUSER_USERNAME = "ten-admin"
$env:DJANGO_SUPERUSER_EMAIL = "email@example.com"
$env:DJANGO_SUPERUSER_PASSWORD = "mat-khau-manh-rieng"
python manage.py bootstrap_admin
```

Mật khẩu phải đạt các quy tắc kiểm tra của Django. Không ghi mật khẩu thật vào
mã nguồn hoặc commit lên Git.

### Bật tính năng OpenAI (không bắt buộc)

```powershell
$env:OPENAI_API_KEY = "API-key-cua-ban"
$env:OPENAI_MODEL = "gpt-4o-mini"
$env:OPENAI_WEB_SEARCH_MODEL = "gpt-6.2-astra"
```

Không có key thì gợi ý phòng, lý do quyết định và báo cáo tuần vẫn chạy bằng
fallback cục bộ. Khi bật OpenAI, dữ liệu phòng và mục đích booking được gửi đến
nhà cung cấp để xử lý; không đưa thông tin cá nhân nhạy cảm vào mục đích đặt.
Sau khi đặt biến môi trường, khởi động lại server. Trang trợ lý có tại
`/assistant/`; có thể hỏi đáp OpenAI hoặc bật tìm kiếm web. Tìm kiếm web trả về
liên kết nguồn và có thể phát sinh phí API. Model tìm kiếm phải được tài khoản
OpenAI của bạn hỗ trợ. API hỏi đáp trả `503` nếu chưa có key; không giả lập kết
quả tìm kiếm.

## Tích hợp Firebase Authentication

Django nhận Firebase ID token qua header `Authorization: Bearer <ID_TOKEN>`,
xác minh token bằng Firebase Admin SDK và tạo/liên kết tài khoản Django theo
Firebase UID. Cloud Firestore là nguồn dữ liệu chính thức cho domain và role.
Nếu chưa có role document, tài khoản mặc định là `USER`. Trường role trong
Django chỉ là bản cache và không được dùng để cấp quyền duyệt.

1. Trong Firebase Console, tạo/chọn project, bật phương thức đăng nhập tại
   **Authentication → Sign-in method**, rồi thêm domain frontend tại
   **Authentication → Settings → Authorized domains**. Tạo Cloud Firestore
   Database trong **Firestore Database → Create database** và chọn location
   phù hợp; location không thể đổi sau khi tạo. Nếu được yêu cầu, bật Cloud
   Firestore API cho project.
2. Web App `RoomlyBooking Web` của project `bookingroomly` đã được cấu hình mặc
   định trong Django để form đăng nhập chạy ngay. Các giá trị Web App là cấu
   hình client công khai, không phải private key.
3. Tạo service account cho backend tại **Project settings → Service accounts**.
   Không gửi hoặc commit file JSON private key.
4. Cấu hình credential cho Django Admin SDK. Với project `bookingroomly`,
   `FIREBASE_PROJECT_ID` và Web App config đã có giá trị mặc định; chỉ override
   `FIREBASE_PROJECT_ID` khi dùng project khác:

```text
FIREBASE_SERVICE_ACCOUNT_JSON=<toan-bo-service-account-json>
CORS_ALLOWED_ORIGINS=https://<project-id>.web.app,https://<project-id>.firebaseapp.com
```

Trên Render, thêm các giá trị này trong **Web Service → Environment**. Local có
thể dùng `FIREBASE_SERVICE_ACCOUNT_JSON` hoặc đặt
`GOOGLE_APPLICATION_CREDENTIALS` trỏ tới file JSON riêng, ví dụ:
`C:\path\to\service-account.json`. Không đưa service-account JSON vào Git hoặc
chat.

Nếu dùng Firebase project/Web App khác, override cấu hình client bằng các biến
môi trường sau. Với project `bookingroomly` hiện tại, không cần bước này:

```powershell
$env:FIREBASE_WEB_API_KEY = "<apiKey-trong-cau-hinh-web>"
$env:FIREBASE_AUTH_DOMAIN = "bookingroomly.firebaseapp.com"
$env:FIREBASE_WEB_APP_ID = "<appId-trong-cau-hinh-web>"
```

Trong Firebase Console, bật **Authentication → Sign-in method → Email/Password**
và đảm bảo tài khoản tồn tại trong Authentication → Users. Sau đó khởi động
lại Django nếu vừa đổi biến môi trường. Trang đăng nhập chỉ dùng Firebase
Email/Password;
không còn form đăng nhập username/mật khẩu Django. Đăng nhập lấy Firebase ID
token và gửi tới `/api/auth/firebase/session/`; backend xác minh token rồi tạo
Django session nội bộ. Backend đọc role từ Firestore ở mỗi lần đăng nhập và
chuyển USER tới trang đặt phòng, APPROVER tới hàng đợi duyệt, ADMIN tới bảng
điều khiển. Các trang quản trị kiểm tra lại role từ Firestore ở từng request;
role bị thiếu mặc định là USER, còn khi không thể truy cập Firestore thao tác
quản trị bị từ chối với lỗi `503`. Đăng nhập username/mật khẩu qua
`/accounts/login/` bị tắt; `/admin/` chỉ dành cho tài khoản kỹ thuật Django.
Firebase Web API key là cấu hình client công khai; service-account JSON mới là
bí mật.

Frontend Firebase đăng nhập bằng Firebase Auth, lấy ID token rồi gửi token đó
khi gọi Django API:

```javascript
import { initializeApp } from "firebase/app";
import { getAuth, signInWithEmailAndPassword } from "firebase/auth";

const firebaseApp = initializeApp({
  apiKey: "<firebase-web-api-key>",
  authDomain: "<project-id>.firebaseapp.com",
  projectId: "<project-id>",
  appId: "<firebase-web-app-id>",
});
const auth = getAuth(firebaseApp);
const credential = await signInWithEmailAndPassword(auth, email, password);
const idToken = await credential.user.getIdToken();
const response = await fetch(
  "https://<django-api-domain>/bookings/api/events/",
  { headers: { Authorization: `Bearer ${idToken}` } },
);
```

Kiểm tra Firebase user trong **Firebase Console → Authentication → Users**;
role chuẩn được lưu ở **Firestore → `users/{uid}` → `role`**. Dữ liệu role hiển
thị trong Django Admin chỉ để tham khảo, không sửa quyền tại đó.

### Phân quyền và khu vực quản trị Roomly

- **USER**: xem phòng đang hoạt động, gửi yêu cầu đặt, theo dõi lịch và danh
  sách chờ của chính mình.
- **APPROVER**: xem hàng đợi và duyệt/từ chối yêu cầu; không được quản lý phòng
  hay phân quyền tài khoản.
- **ADMIN**: quản lý phòng, vai trò và toàn bộ yêu cầu đặt lịch.

Các trang quản trị nằm dưới `/manage/`: tổng quan ở `/manage/`, quản lý phòng ở
`/manage/rooms/`, hàng đợi ở `/manage/bookings/` và phân quyền ở
`/manage/users/roles/`. Tại trang phân quyền, ADMIN nhập email tài khoản đích
và chọn USER, APPROVER hoặc ADMIN. Không thể tự đổi vai trò của chính mình.
Lịch sử quyết định duyệt/từ chối lưu người xử lý và lý do. Xóa phòng được thực
hiện bằng cách ngừng hoạt động để giữ lịch sử booking; phòng có lịch sắp tới
không thể bị giảm sức chứa xuống thấp hơn số người đã đăng ký.

Bảng điều khiển hiện có tổng quan số phòng/yêu cầu chờ, quản lý thiết bị và sức
chứa, lọc danh sách phòng, duyệt/từ chối kèm lý do, cùng chức năng phân quyền.
Khi quy mô tăng, nên bổ sung phân trang/tìm kiếm booking, luồng hủy booking đã
duyệt, nhật ký hoạt động đầy đủ, báo cáo/export và công cụ xử lý danh sách chờ.

## Django và FastAPI dùng chung Cloud Firestore

Django đọc/ghi domain qua repository và service trong `firebase_api/`; FastAPI
là API tùy chọn trên cùng các service. Cả hai xác minh Firebase ID token, đọc
phòng từ `rooms/{room_id}`, lưu booking vào `bookings/{booking_id}` và tạo
`calendar_events/{booking_id}` khi đơn được duyệt. Người dùng được lấy từ token,
không nhận `user_id` do client tự gửi. Role duyệt lấy từ
`users/{firebase_uid}.role` trong Firestore (`APPROVER` hoặc `ADMIN`).

Cài và chạy API trong PowerShell:

```powershell
python -m pip install -r requirements-firebase-api.txt
$env:FIREBASE_PROJECT_ID = "bookingroomly"
$env:GOOGLE_APPLICATION_CREDENTIALS = "C:\duong-dan-rieng\service-account.json"
$env:CORS_ALLOWED_ORIGINS = "http://localhost:5173,https://<domain-frontend-cua-ban>"
python -m uvicorn firebase_api.main:app --reload --host 127.0.0.1 --port 8001
```

Đặt service-account JSON ở nơi riêng tư; không đưa nội dung JSON vào Git hoặc
chat. Mỗi document phòng cần có `capacity` (số nguyên), `is_active` (boolean)
và `room_type`.

Để cấp quyền ADMIN lần đầu, tìm UID tại **Firebase Console → Authentication →
Users**, rồi tạo document `users/{uid}` trong Firestore với
`{"role":"ADMIN"}`. Chỉ làm bước này cho tài khoản quản trị đầu tiên, từ
Firebase Console có quyền quản lý; client không được phép ghi role. Sau đó
ADMIN có thể đổi vai trò trong giao diện Roomly hoặc cấp role qua
`PATCH /users/{uid}/role` với body
`{"role":"APPROVER"}`, `{"role":"USER"}` hoặc `{"role":"ADMIN"}`. Tài khoản
đích phải tồn tại trong Firebase Authentication; API không cho ADMIN tự đổi
role của chính mình. Khi Firestore không truy cập được, các thao tác cần kiểm
tra role bị từ chối với lỗi `503` thay vì cấp quyền theo dữ liệu cũ.

Các endpoint chính:

- `POST /bookings` — tạo đơn `PENDING`; body gồm `room_id`, `start_time`,
  `end_time`, `attendee_count`, `purpose`.
- `POST /rooms/{room_id}/waitlist` — thêm vào `waitlist` với trạng thái
  `WAITING`; chỉ chấp nhận khi có booking `APPROVED` giao với thời gian yêu cầu.
- `POST /bookings/{booking_id}/decision` — body
  `{"decision":"APPROVED"}` hoặc `{"decision":"REJECTED","reason":"..."}`;
  duyệt thành công sinh `qr_code_token` và ghi notification in-app cho người
  đặt vào `users/{uid}/notifications/`; boilerplate chưa gửi push FCM.
- `PATCH /users/{uid}/role` — chỉ ADMIN; đổi role Firebase user thành `USER`,
  `APPROVER` hoặc `ADMIN`.
- `GET /rooms/{room_id}/calendar?start_time=<ISO>&end_time=<ISO>` — lấy sự
  kiện đã duyệt trong khoảng thời gian.
- API cần `Authorization: Bearer <Firebase ID token>`. Mở `/docs` để xem
  OpenAPI UI.

Trang **/bookings/calendar/** dùng Firestore `onSnapshot` để cập nhật lịch đã
duyệt theo tuần/phòng. Menu **Thông báo** cũng nghe realtime subcollection
`users/{uid}/notifications`; rules chỉ cho user đã đăng nhập đọc event và thông
báo của chính họ, đồng thời cấm client tự ghi dữ liệu. Một frontend riêng có
thể truy vấn lịch bằng mẫu:

```javascript
import { collection, onSnapshot, query, where } from "firebase/firestore";

const eventsQuery = query(
  collection(db, "calendar_events"),
  where("room_id", "==", roomId),
  where("start_time", "<", weekEnd),
  where("end_time", ">", weekStart),
);
const unsubscribe = onSnapshot(eventsQuery, (snapshot) => {
  renderCalendar(snapshot.docs.map((doc) => ({ id: doc.id, ...doc.data() })));
});
```

Deploy rules và indexes từ thư mục gốc bằng Firebase CLI:

```powershell
firebase deploy --only firestore:rules,firestore:indexes --config firebase_api/firebase.json --project bookingroomly
```

Có thể deploy FastAPI thành Render Web Service riêng, giữ Django service hiện
tại: Build Command là `pip install -r requirements-firebase-api.txt`, Start
Command là `uvicorn firebase_api.main:app --host 0.0.0.0 --port $PORT`. Cấu hình
`FIREBASE_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS` (hoặc
`FIREBASE_SERVICE_ACCOUNT_JSON`) và `CORS_ALLOWED_ORIGINS` trong Environment;
không commit service-account JSON.

**Cơ chế chống trùng:** từng transaction đọc document phòng, truy vấn booking
đã `APPROVED` có thể giao thời gian, rồi cập nhật `booking_lock_version` của
cùng document phòng và ghi booking/trạng thái/event trong một commit nguyên
tử. Việc cập nhật cùng document buộc các transaction cùng phòng phải tuần tự
hóa; khi có xung đột Firestore retry transaction, nên lần retry đọc được booking
mới nhất trước khi quyết định. Tất cả luồng tạo và duyệt phải đi qua backend
này (Admin SDK bỏ qua Firestore Security Rules). Đơn `PENDING` không chặn lịch;
mọi lần duyệt đều kiểm tra xung đột lại. Firestore `onSnapshot` nhận event mới
sau khi transaction duyệt được commit.

## API chính

Các API chấp nhận session Django hiện tại hoặc Firebase Bearer ID token.
Request ghi dữ liệu dùng `Content-Type: application/json`; Firebase token chỉ
được chấp nhận sau khi backend xác minh chữ ký, project và trạng thái thu hồi.
Request dùng session tiếp tục được bảo vệ bằng CSRF. CORS chỉ cho phép các origin
được liệt kê trong `CORS_ALLOWED_ORIGINS`. Ngoại lệ là API check-in tại cửa:
API này xác thực bằng QR token ngẫu nhiên, không yêu cầu session người dùng.

- `GET /bookings/api/events/?start=<ISO>&end=<ISO>` — sự kiện cho FullCalendar;
  có thể thêm `room_id`.
- `POST /bookings/api/rooms/<room_id>/bookings/` — tạo booking với
  `start_time`, `end_time`, `attendee_count`, `purpose`.
- `POST /bookings/api/rooms/<room_id>/waitlist/` — thêm vào danh sách chờ khi
  thời gian có booking đã duyệt.
- `POST /bookings/api/bookings/<booking_id>/decision/` — duyệt/từ chối bằng
  `{"decision":"APPROVED"}` hoặc `{"decision":"REJECTED"}`; cần role
  `APPROVER` hoặc `ADMIN`.
- `GET /bookings/api/bookings/<booking_id>/qr/` — trả QR SVG cho chủ booking
  đang `APPROVED`; người dùng mở “Lịch đặt của tôi” để xem QR.
- `POST /bookings/api/check-in/` — thiết bị quét gửi
  `{"qr_code_token":"<uuid>"}`. Chỉ booking `APPROVED` được check-in trong
  khoảng 15 phút trước/sau giờ bắt đầu; token dùng một lần. Thành công trả về
  `booking_id`, `status: "CHECKED_IN"` và `checked_in_at`.
- `POST /api/ai/suggest-room/` — nhận `{"requirement":"..."}` và gợi ý phòng.
- `POST /api/ai/ask/` — nhận `{"question":"...","web_search":true}` để hỏi đáp;
  đặt `web_search` thành `false` nếu không cần tìm web.
- `POST /api/ai/bookings/<booking_id>/decision-reason/` — tạo nháp lý do;
  không tự thay đổi quyết định booking.
- `POST /api/ai/weekly-usage/` — tóm tắt booking trong 7 ngày gần nhất.

## Triển khai Render

Nếu muốn lưu Django session qua các lần deploy, tạo PostgreSQL trên Render, sau
đó cấu hình các biến môi trường cho Web Service:
`DATABASE_URL`, `SECRET_KEY`, `ALLOWED_HOSTS`,
`DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL`,
`DJANGO_SUPERUSER_PASSWORD`; thêm `OPENAI_API_KEY` nếu cần dùng AI. Để bật
Firebase, cấu hình thêm `FIREBASE_PROJECT_ID`,
`FIREBASE_SERVICE_ACCOUNT_JSON`, `CORS_ALLOWED_ORIGINS`.
Render chạy `build.sh` để cài thư viện, migrate, tạo admin nếu đã cấu hình và
thu thập static files.
