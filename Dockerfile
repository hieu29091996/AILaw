# Sử dụng image chính thức của Playwright (đã bao gồm các thư viện cần dùng cho browser)
FROM mcr.microsoft.com/playwright/python:v1.40.0-jammy

# Thiết lập thư mục làm việc trong container
WORKDIR /app

# Copy file requirements và cài đặt thư viện Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Cài đặt trình duyệt Chromium cho Playwright
RUN playwright install chromium

# Copy toàn bộ mã nguồn vào thư mục /app trong container
COPY . .

# Expose port 8000 ra bên ngoài
EXPOSE 8000

# Khởi chạy server FastAPI bằng Uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
