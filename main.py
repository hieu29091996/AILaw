import faiss
import numpy as np
import asyncio
import httpx
import warnings
import os
import re
import time
import io
import traceback
from typing import Optional, List
from PIL import Image

# Tắt các cảnh báo không cần thiết
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", module="urllib3")

from fastapi import FastAPI, HTTPException, Query, UploadFile, File, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from pymongo import MongoClient
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import google.generativeai as genai
import PyPDF2
import docx
import uvicorn

# ==========================================
# 1. CẤU HÌNH HỆ THỐNG
# ==========================================
app = FastAPI(title="AI Legal Vietnam - Backend Core")

# Cấu hình CORS để Frontend có thể gọi API nếu chạy khác port
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

print("🚀 Đang tải mô hình AI (SentenceTransformer)...")
# Mô hình này rất tốt cho tiếng Việt
embedder = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
EMBEDDING_DIM = embedder.get_sentence_embedding_dimension()

# --- GEMINI CONFIG ---
# SỬA LỖI: Thay 'gemini-2.5-flash' bằng 'gemini-1.5-flash'
GEMINI_API_KEY = "AIzaSyAmTkjlwUiz5yFLGIBRIyXaig-9GTtk3mc"
genai.configure(api_key=GEMINI_API_KEY)
llm_model = genai.GenerativeModel('gemini-flash-latest')

# --- MONGODB CONFIG ---
MONGO_URI = "mongodb://10.17.92.237:27017/"
try:
    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2000)
    db = mongo_client["AILegal"]
    collection = db["PhapLuat"]
    his_collection = db["HisCrawl"]
    # Kiểm tra kết nối
    mongo_client.server_info()
    print("✅ Đã kết nối MongoDB thành công.")
except Exception as e:
    print(f"❌ Lỗi kết nối MongoDB: {e}")

# --- GLOBAL STATE ---
index = faiss.IndexFlatL2(EMBEDDING_DIM)
faiss_db = []
auto_crawl_state = {
    "running": False, 
    "task": None, 
    "interval_minutes": 30,
    "last_crawl_time": None, 
    "total_crawled": 0
}

# ==========================================
# 2. HÀM BỔ TRỢ & SYNC DỮ LIỆU
# ==========================================

async def generate_with_retry(model, prompt_data, retries=3):
    """Hàm gọi Gemini với cơ chế thử lại nếu gặp lỗi Quota (429)"""
    for i in range(retries):
        try:
            # Nếu prompt_data là list (dùng cho OCR/Ảnh), gửi trực tiếp
            # Nếu là string, gửi string
            return await model.generate_content_async(prompt_data)
        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg:
                wait_time = 5 * (i + 1)
                print(f"⚠️ Hết quota, đang thử lại sau {wait_time}s...")
                await asyncio.sleep(wait_time)
            else:
                print(f"❌ Lỗi Gemini: {err_msg}")
                raise e
    return None

def sync_mongo_to_faiss():
    """Đồng bộ toàn bộ dữ liệu từ MongoDB vào Vector DB (FAISS) khi khởi động"""
    global faiss_db, index
    try:
        all_laws = list(collection.find({}, {"_id": 0}))
        if all_laws:
            print(f"⏳ Đang mã hóa {len(all_laws)} điều luật vào FAISS...")
            texts = [f"{l['law_name']} {l['article']}: {l['content']}" for l in all_laws]
            vectors = embedder.encode(texts)
            
            # Reset index cũ
            index = faiss.IndexFlatL2(EMBEDDING_DIM)
            index.add(np.array(vectors).astype("float32"))
            faiss_db = all_laws
            print(f"✅ Đồng bộ thành công {len(all_laws)} điều luật.")
        else:
            print("ℹ️ Cơ sở dữ liệu MongoDB hiện đang trống.")
    except Exception as e:
        print(f"❌ Lỗi khi đồng bộ FAISS: {e}")

# Chạy đồng bộ khi bắt đầu
sync_mongo_to_faiss()

# ==========================================
# 3. ENDPOINTS XỬ LÝ CHÍNH
# ==========================================

@app.get("/", response_class=HTMLResponse)
async def home():
    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>Backend is running. index.html not found.</h1>"

@app.post("/ask_ai")
async def ask_api(query: str):
    """Endpoint xử lý câu hỏi tư vấn pháp luật"""
    try:
        if not faiss_db:
            print("⚠️ FAISS rỗng. Đang thử đồng bộ lại từ MongoDB...")
            sync_mongo_to_faiss()
            if not faiss_db:
                return {"answer": "Hệ thống chưa có dữ liệu pháp luật. Vui lòng kiểm tra kết nối MongoDB hoặc sử dụng chức năng 'Cào dữ liệu' trước."}

        # 1. Tìm kiếm ngữ cảnh liên quan (RAG)
        qv = embedder.encode([query]).astype("float32")
        # Lấy top 5 kết quả liên quan nhất
        D, I = index.search(qv, 5)
        
        context_parts = []
        for i in I[0]:
            if i != -1 and i < len(faiss_db):
                item = faiss_db[i]
                context_parts.append(f"[{item['law_name']} - {item['article']}]: {item['content']}")
        
        context = "\n\n".join(context_parts)
        
        # 2. Xây dựng Prompt cho Gemini
        prompt = f"""Bạn là Trợ lý Pháp luật Việt Nam chuyên nghiệp.
Dựa vào các điều luật dưới đây, hãy trả lời câu hỏi của người dùng một cách chính xác, có căn cứ.

NGỮ CẢNH:
{context}

CÂU HỎI: {query}

YÊU CẦU:
- Trích dẫn rõ Điều mấy, Luật nào.
- Nếu không tìm thấy thông tin trong ngữ cảnh, hãy trả lời dựa trên kiến thức pháp luật chung của bạn nhưng có lưu ý người dùng.
- Trình bày mạch lạc, dễ hiểu.
"""
        
        response = await generate_with_retry(llm_model, prompt)
        return {"answer": response.text if response else "AI không thể trả lời lúc này."}

    except Exception as e:
        traceback.print_exc()
        return {"answer": f"Lỗi hệ thống: {str(e)}"}

@app.post("/ocr_ask")
async def ocr_api(image: UploadFile = File(...), question: str = Form("")):
    """Xử lý hình ảnh, OCR và trả lời dựa trên nội dung ảnh"""
    try:
        img_data = await image.read()
        img = Image.open(io.BytesIO(img_data))
        
        # 1. Nhận diện văn bản trong ảnh
        ocr_prompt = "Hãy trích xuất toàn bộ văn bản có trong hình ảnh này một cách chính xác."
        ocr_res = await generate_with_retry(llm_model, [ocr_prompt, img])
        ocr_text = ocr_res.text if ocr_res else ""
        
        # 2. Tìm kiếm luật liên quan dựa trên văn bản OCR hoặc câu hỏi kèm theo
        search_query = question if question else ocr_text[:200]
        qv = embedder.encode([search_query]).astype("float32")
        _, I = index.search(qv, 3)
        
        ctx = ""
        if faiss_db:
            ctx = "\n".join([f"[{faiss_db[i]['law_name']}]: {faiss_db[i]['content']}" for i in I[0] if i != -1])
        
        # 3. Tổng hợp câu trả lời
        final_prompt = f"Văn bản từ ảnh: {ocr_text}\n\nLuật liên quan: {ctx}\n\nCâu hỏi: {question}\nHãy giải quyết vấn đề dựa trên các thông tin trên."
        final_res = await generate_with_retry(llm_model, final_prompt)
        
        return {"ocr_text": ocr_text, "answer": final_res.text if final_res else "Lỗi xử lý AI."}
    except Exception as e:
        return {"answer": f"Lỗi OCR: {str(e)}"}

# ==========================================
# 4. ENDPOINTS CÀO DỮ LIỆU (CRAWLER)
# ==========================================

async def process_crawl(url, law_id, law_name=""):
    """Hàm lõi để bóc tách nội dung từ Thư Viện Pháp Luật sử dụng Playwright bypass Cloudflare"""
    from playwright.async_api import async_playwright
    try:
        async with async_playwright() as p:
            # Bypass anti-bot by using a real browser engine
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = await context.new_page()
            
            # Navigate and explicitly wait for the site content to render past Cloudflare "Just a moment..."
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            
            # Wait a few seconds to let any Javascript decode the actual text
            await asyncio.sleep(2) 
            
            content = await page.content()
            await browser.close()
            
        soup = BeautifulSoup(content, 'html.parser')
        name = law_name or (soup.find('h1').text.strip() if soup.find('h1') else "Văn bản Luật")
        
        # Tìm nội dung văn bản
        content_div = (
            soup.find('div', {'id': 'content'}) or 
            soup.find('div', {'class': 'content'}) or 
            soup.find('div', {'id': 'noidung'}) or
            soup.find('div', {'id': 'ctl00_Content_ThongTinVB_divNoiDung'}) or
            soup.find('div', {'id': 'doc-content'})
        )
        if not content_div:
            return {"status": "error", "message": "Không tìm thấy nội dung văn bản. Có thể do Cloudflare chặn hoặc cấu trúc web thay đổi.", "count": 0}
            
        text = content_div.get_text(separator="\n")
        # Tách theo Điều...
        parts = re.split(r'(Điều\s+\d+[.:])', text)
        
        added = 0
        for i in range(1, len(parts)-1, 2):
            art_name = parts[i].strip()
            art_cont = parts[i+1].strip()[:5000] # Giới hạn độ dài mỗi điều
            
            if len(art_cont) < 20: continue
            
            # Lưu vào MongoDB nếu chưa tồn tại
            if not collection.find_one({"law_id": law_id, "article": art_name}):
                doc = {
                    "law_id": law_id, 
                    "law_name": name, 
                    "article": art_name, 
                    "content": art_cont, 
                    "created_at": time.time()
                }
                collection.insert_one(doc)
                
                # Cập nhật Vector DB tức thì
                v = embedder.encode([f"{name} {art_name}: {art_cont}"])
                index.add(np.array(v).astype("float32"))
                faiss_db.append(doc)
                added += 1
                
        return {"status": "success", "count": added, "message": f"Thành công: +{added} điều luật."}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": f"Lỗi cào dữ liệu: {str(e)}", "count": 0}

@app.post("/crawl_and_train")
async def crawl_api(req: dict):
    # Nhận dữ liệu từ JSON body
    url = req.get("url")
    law_id = req.get("law_id")
    law_name = req.get("law_name", "")
    
    res = await process_crawl(url, law_id, law_name)
    
    # Lưu lịch sử
    log = {
        "time": time.strftime("%H:%M:%S %d/%m/%Y"), 
        "url": url, "type": "manual", 
        "status": res["status"], 
        "articles_added": res["count"],
        "created_at": time.time()
    }
    his_collection.insert_one(log)
    return res

@app.get("/stats")
async def get_stats():
    return {
        "total_laws_in_faiss": index.ntotal,
        "total_laws_in_memory": len(faiss_db),
        "auto_crawl_running": auto_crawl_state["running"],
        "last_crawl_time": auto_crawl_state["last_crawl_time"]
    }

@app.post("/crawl_file")
async def crawl_file_api(file: UploadFile = File(...), law_id: str = Form(...), law_name: str = Form("")):
    try:
        content = await file.read()
        text = ""
        filename = file.filename.lower()
        if filename.endswith(".pdf"):
            reader = PyPDF2.PdfReader(io.BytesIO(content))
            for page in reader.pages:
                text += page.extract_text() + "\n"
        elif filename.endswith(".docx"):
            doc = docx.Document(io.BytesIO(content))
            for para in doc.paragraphs:
                text += para.text + "\n"
        elif filename.endswith(".txt"):
            text = content.decode("utf-8")
        else:
            return {"status": "error", "message": "Định dạng file không hỗ trợ."}

        if not text.strip():
            return {"status": "error", "message": "Không tìm thấy nội dung văn bản."}

        parts = re.split(r'(Điều\s+\d+[.:])', text)
        added = 0
        name = law_name or filename
        for i in range(1, len(parts)-1, 2):
            art_name = parts[i].strip()
            art_cont = parts[i+1].strip()[:5000]
            if len(art_cont) < 20: continue
            if not collection.find_one({"law_id": law_id, "article": art_name}):
                doc = {"law_id": law_id, "law_name": name, "article": art_name, "content": art_cont, "created_at": time.time()}
                collection.insert_one(doc)
                v = embedder.encode([f"{name} {art_name}: {art_cont}"])
                index.add(np.array(v).astype("float32"))
                faiss_db.append(doc)
                added += 1

        his_collection.insert_one({"time": time.strftime("%H:%M:%S %d/%m/%Y"), "url": filename, "type": "file", "status": "success", "articles_added": added, "created_at": time.time()})
        return {"status": "success", "count": added, "message": f"Thành công: +{added} điều luật từ file."}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": f"Lỗi xử lý file: {str(e)}"}

@app.post("/crawl_category")
async def crawl_category_api(req: dict):
    cat_url = req.get("category_url")
    if not cat_url:
        return {"status": "error", "message": "Thiếu category_url"}
    
    from playwright.async_api import async_playwright
    from urllib.parse import urljoin
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(cat_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)
            content = await page.content()
            await browser.close()
            
        soup = BeautifulSoup(content, 'html.parser')
        links = soup.find_all('a', href=True)
        valid_links = []
        for a in links:
            href = a['href']
            if '/van-ban/' in href and '.aspx' in href:
                full_url = urljoin("https://thuvienphapluat.vn", href)
                if full_url not in valid_links:
                    valid_links.append(full_url)
                    
        if not valid_links:
            return {"status": "error", "message": "Không tìm thấy link văn bản."}
            
        valid_links = valid_links[:5] # Limit 5
        total_added = 0
        for url in valid_links:
            law_id = url.split('/')[-1].replace('.aspx', '')
            res = await process_crawl(url, law_id, "")
            if res.get("status") == "success":
                total_added += res.get("count", 0)
                
        his_collection.insert_one({"time": time.strftime("%H:%M:%S %d/%m/%Y"), "url": cat_url, "type": "category", "status": "success", "articles_added": total_added, "created_at": time.time()})
        return {"status": "success", "count": total_added, "message": f"Cào hàng loạt thành công: +{total_added} điều luật."}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": f"Lỗi cào hàng loạt: {str(e)}"}

async def auto_crawl_task_func(url, interval_minutes):
    while auto_crawl_state.get("running"):
        try:
            law_id = url.split('/')[-1].replace('.aspx', '') + str(int(time.time()))
            res = await process_crawl(url, law_id, "")
            added = res.get("count", 0) if res and res.get("status") == "success" else 0
            auto_crawl_state["total_crawled"] += added
            auto_crawl_state["last_crawl_time"] = time.strftime("%H:%M:%S %d/%m/%Y")
            his_collection.insert_one({
                "time": auto_crawl_state["last_crawl_time"], 
                "url": url, "type": "auto", 
                "status": res.get("status", "error"), 
                "articles_added": added, 
                "created_at": time.time()
            })
        except Exception as e:
            pass
        await asyncio.sleep(interval_minutes * 60)

@app.post("/auto_crawl/start")
async def start_auto_crawl(req: dict):
    url = req.get("url")
    interval = int(req.get("interval", 30))
    if not url: return {"status": "error", "message": "Thiếu URL"}
    if auto_crawl_state.get("running"):
        return {"status": "error", "message": "Auto crawl đang chạy rồi."}
    auto_crawl_state["running"] = True
    auto_crawl_state["interval_minutes"] = interval
    task = asyncio.create_task(auto_crawl_task_func(url, interval))
    auto_crawl_state["task"] = task
    return {"status": "success", "message": "Đã bắt đầu cào tự động."}

@app.post("/auto_crawl/stop")
async def stop_auto_crawl():
    if not auto_crawl_state.get("running"):
        return {"status": "error", "message": "Auto crawl chưa chạy."}
    auto_crawl_state["running"] = False
    if "task" in auto_crawl_state and auto_crawl_state["task"]:
        auto_crawl_state["task"].cancel()
        auto_crawl_state["task"] = None
    return {"status": "success", "message": "Đã dừng cào tự động."}

@app.get("/crawl_history")
async def get_crawl_history(limit: int = 50):
    try:
        logs = list(his_collection.find({}, {"_id": 0}).sort("created_at", -1).limit(limit))
        return {"status": "success", "logs": logs}
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ==========================================
# 5. KHỞI CHẠY
# ==========================================

if __name__ == "__main__":
    # Chạy ứng dụng tại port 8000
    uvicorn.run(app, host="0.0.0.0", port=8000)