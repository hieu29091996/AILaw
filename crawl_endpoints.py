
import PyPDF2
import docx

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
    
    # We need to extract all a hrefs and run process_crawl
    # Because of cloudflare, we need to use playwright here to get the list of links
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
            return {"status": "error", "message": "Không tìm thấy link văn bản nào."}
            
        # Due to time constraints, limit to top 5 links to avoid timing out the API response
        valid_links = valid_links[:5]
        total_added = 0
        for i, url in enumerate(valid_links):
            # parse law_id from url roughly
            law_id = url.split('/')[-1].replace('.aspx', '')
            res = await process_crawl(url, law_id, "")
            if res.get("status") == "success":
                total_added += res.get("count", 0)
                
        his_collection.insert_one({"time": time.strftime("%H:%M:%S %d/%m/%Y"), "url": cat_url, "type": "category", "status": "success", "articles_added": total_added, "created_at": time.time()})
        return {"status": "success", "count": total_added, "message": f"Đã cào hàng loạt. Thêm {total_added} điều luật."}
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
            his_collection.insert_one({"time": auto_crawl_state["last_crawl_time"], "url": url, "type": "auto", "status": res.get("status", "error"), "articles_added": added, "created_at": time.time()})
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
    # Create background task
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

