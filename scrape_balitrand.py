import os, re, time, hashlib, csv, json
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag
import requests
from bs4 import BeautifulSoup
from urllib.robotparser import RobotFileParser

BASE = "https://www.balitrand.fr/"
SEEDS = [
    BASE,  # головна
    "https://www.balitrand.fr/fr/plan-du-site.html",  # карта сайту
]
DOMAIN = urlparse(BASE).netloc
OUT_DIR = "output_balitrand"
PAGES_DIR = os.path.join(OUT_DIR, "pages")
os.makedirs(PAGES_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; edu-scraper/1.0; +https://example.com/bot-info)"
}

# ---- PDF (ReportLab) ----
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4

def save_pdf(filepath, title, url, text):
    doc = SimpleDocTemplate(filepath, pagesize=A4)
    styles = getSampleStyleSheet()
    story = []
    story.append(Paragraph(f"<b>{title}</b>", styles["Title"]))
    story.append(Paragraph(url, styles["Normal"]))
    story.append(Spacer(1, 12))
    # Escaping handled by Paragraph; long text is fine
    for para in text.split("\n"):
        if para.strip():
            story.append(Paragraph(para, styles["BodyText"]))
    doc.build(story)

# ---- Робота з robots.txt (може бути відсутній) ----
def can_fetch(url):
    try:
        rp = RobotFileParser()
        rp.set_url(urljoin(BASE, "/robots.txt"))
        rp.read()
        return rp.can_fetch(HEADERS["User-Agent"], url)
    except Exception:
        # Якщо robots.txt недоступний — поводимось обережно (малий rate-limit)
        return True

# ---- Корисні утиліти ----
def norm_url(u):
    u = urldefrag(u)[0]  # прибрати #якорі
    return u

def same_domain(u):
    return urlparse(u).netloc == DOMAIN

def is_html(resp):
    ctype = resp.headers.get("Content-Type", "")
    return "text/html" in ctype or "application/xhtml" in ctype

def url_to_id(u):
    # стабільне коротке ім'я файлу
    return hashlib.md5(u.encode("utf-8")).hexdigest()[:12]

def sanitize_filename(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)

# ---- Основна логіка ----
def crawl(max_pages=150, delay=1.0):
    visited = set()
    q = deque()
    for s in SEEDS:
        q.append(s)

    # CSV зведення
    csv_path = os.path.join(OUT_DIR, "summary.csv")
    csv_file = open(csv_path, "w", newline="", encoding="utf-8")
    csv_writer = csv.DictWriter(csv_file, fieldnames=["site", "url", "title", "txt_path", "json_path", "xml_path", "pdf_path"])
    csv_writer.writeheader()

    # JSONL (по запису на сторінку)
    jsonl_path = os.path.join(OUT_DIR, "pages.jsonl")
    jsonl_file = open(jsonl_path, "w", encoding="utf-8")

    session = requests.Session()
    session.headers.update(HEADERS)
    count = 0

    while q and count < max_pages:
        url = norm_url(q.popleft())
        if url in visited or not same_domain(url):
            continue
        visited.add(url)

        if not can_fetch(url):
            print("[robots] skipped", url)
            continue

        try:
            resp = session.get(url, timeout=20)
        except Exception as e:
            print("[error]", url, e)
            continue

        if resp.status_code != 200 or not is_html(resp):
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        title = (soup.title.string.strip() if soup.title and soup.title.string else "")
        raw_text = soup.get_text("\n", strip=True)  # НЕОЧИЩЕНИЙ текст, як ти просив

        # ---- збереження форматів ----
        uid = url_to_id(url)
        base_name = sanitize_filename(f"{uid}")
        txt_path = os.path.join(PAGES_DIR, base_name + ".txt")
        json_path = os.path.join(PAGES_DIR, base_name + ".json")
        xml_path = os.path.join(PAGES_DIR, base_name + ".xml")
        pdf_path = os.path.join(PAGES_DIR, base_name + ".pdf")

        # TXT
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(raw_text)

        # JSON (на сторінку)
        page_obj = {"site": DOMAIN, "url": url, "title": title, "text": raw_text}
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(page_obj, f, ensure_ascii=False, indent=2)
        # JSONL (у загальний файл)
        jsonl_file.write(json.dumps(page_obj, ensure_ascii=False) + "\n")

        # XML (простий)
        def xml_escape(s):
            return (s.replace("&", "&amp;")
                     .replace("<", "&lt;")
                     .replace(">", "&gt;"))
        xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<page>
  <site>{xml_escape(DOMAIN)}</site>
  <url>{xml_escape(url)}</url>
  <title>{xml_escape(title)}</title>
  <text>{xml_escape(raw_text)}</text>
</page>"""
        with open(xml_path, "w", encoding="utf-8") as f:
            f.write(xml_content)

        # PDF (простий текстовий рендер)
        save_pdf(pdf_path, title or url, url, raw_text)

        # CSV-рядок
        csv_writer.writerow({
            "site": DOMAIN,
            "url": url,
            "title": title,
            "txt_path": txt_path,
            "json_path": json_path,
            "xml_path": xml_path,
            "pdf_path": pdf_path,
        })

        count += 1
        print(f"[{count}] saved {url}")
        time.sleep(delay)  # ввічливе навантаження

        # Додаємо нові посилання в чергу
        for a in soup.find_all("a", href=True):
            nxt = urljoin(url, a["href"])
            nxt = norm_url(nxt)
            # тільки той самий домен, без виходу назовні
            if same_domain(nxt) and nxt not in visited:
                q.append(nxt)

    jsonl_file.close()
    csv_file.close()
    print("Done. Pages:", count)

if __name__ == "__main__":
    crawl(max_pages=200, delay=1.2)
