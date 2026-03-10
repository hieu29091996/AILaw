# 🚀 Hướng dẫn Đưa Website AI Pháp Luật Lên Mạng (Deploy)

Hệ thống của bạn có sử dụng **Playwright (Cào dữ liệu web giả lập)**, **FAISS (Lưu Vector trong RAM)** và **Mô hình AI tải về máy**. Vì vậy, cách tốt nhất và ít lỗi nhất để đưa web này lên mạng là dùng **Docker**.

Tôi đã tạo sẵn cho bạn các file cần thiết trong thư mục dự án gồm:
- `requirements.txt`: Chứa danh sách toàn bộ các thư viện Python cần thiết.
- `Dockerfile`: Chứa công thức để máy chủ tự động cài đặt Python, Playwright, Chrome và khởi chạy code của bạn.
- `.dockerignore`: Giúp loại bỏ rác khi đẩy code lên mạng.
- `.env.example`: File mẫu chứa các biến môi trường (Database, API Key) bảo mật.

Dưới đây là 2 cách phổ biến và dễ nhất để bạn Deploy dự án này ra Internet:

---

## Cách 1: Deploy miễn phí bằng dịch vụ Render (Dễ nhất cho người mới)

Render.com cho phép bạn deploy ứng dụng trực tiếp từ Github thông qua Docker.

**Bước 1:** Đưa code của bạn lên Github.
- Đăng nhập Github, tạo một repository mới.
- Khởi tạo git và push toàn bộ thư mục `main.py` này lên Github của bạn.
  *(Nhớ đổi tên thư mục `main.py` thành tên dự án, ví dụ `AI-Legal-Vietnam` để khỏi nhầm lẫn nhé).*

**Bước 2:** Đổi địa chỉ kết nối MongoDB sang Cloud (Rất Quan Trọng).
- Server trên mạng sẽ **không thể** đọc được IP `10.17.92.237` (Mạng LAN của bạn).
- Bạn cần đăng ký 1 tài khoản [MongoDB Atlas](https://www.mongodb.com/cloud/atlas/register) miễn phí.
- Tạo Database, lấy chuỗi kết nối (URI) dạng: `mongodb+srv://admin:matkhau@cluster0...`
- Lưu URI này lại.

**Bước 3:** Tạo Web Service trên Render.
1. Đăng nhập [Render.com](https://render.com/).
2. Bấm **New** -> **Web Service**.
3. Chọn Repository Github chứa code của bạn mà bạn vừa Push lên.
4. Ở phần **Environment**, chọn **Docker**.
5. Kéo xuống phần **Environment Variables (Biến môi trường)**, thêm 2 biến sau:
   - `GEMINI_API_KEY` = `Giá trị Key Gemini của bạn`
   - `MONGO_URI` = `Chuỗi kết nối MongoDB Atlas của bạn ở Bước 2`
6. Chọn cấu hình máy chủ (Cần RAM tối thiểu 1GB-2GB do mô hình FAISS/SentenceTransformer khá nặng). Nếu Render báo lỗi thiếu RAM khi build miễn phí, bạn có thể cân nhắc Cách 2.
7. Bấm **Create Web Service** và chờ Render tự động Build & Chạy web cho bạn.

---

## Cách 2: Deploy lên Máy chủ ảo VPS cá nhân (Khuyên Dùng)

Nếu bạn có một VPS (DigitalOcean, Vultr, Azure, AWS) chạy Ubuntu. Bạn triển khai rất dễ dàng chỉ qua vài dòng lệnh.

**Bước 1:** Đăng nhập vào VPS và cài đặt Docker
```bash
sudo apt update
sudo apt install docker.io docker-compose -y
```

**Bước 2:** Clone code dự án về VPS
```bash
git clone https://github.com/Tên-Của-Bạn/AI-Legal-Vietnam.git
cd AI-Legal-Vietnam
```

**Bước 3:** Cấu hình biến môi trường
Tạo file `.env` bằng lệnh:
```bash
nano .env
```
Và dán mã sau vào (Thay bằng key thật của bạn, nếu bạn cài MongoDB trên cùng VPS này thì giữ link Local, nếu không phải dùng link Atlas):
```text
GEMINI_API_KEY=AIzaSyAmTkjlwUiz5yFLGIBRIyXaig-9GTtk3mc
MONGO_URI=mongodb://localhost:27017/  # Hoặc dùng link MongoDB Atlas của bạn
```
Bấm `Ctrl+X` -> `Y` -> `Enter` để lưu.

**Bước 4:** Xây dựng và Khởi chạy Docker
Quay lại terminal, chạy lệnh sau:
```bash
# Xây dựng Image (Mất tầm 5-10 phút để tải Playwright và các thư viện)
sudo docker build -t ai-legal-web .

# Khởi chạy Container ở Port 80
sudo docker run -d -p 80:8000 --env-file .env --name aibot ai-legal-web
```

Thành công! Bây giờ bạn chỉ việc gõ Địa chỉ IP của VPS lên trình duyệt là website sẽ chạy.
