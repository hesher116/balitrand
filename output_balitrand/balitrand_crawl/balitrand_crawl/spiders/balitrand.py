import os, re, pathlib
import scrapy
from urllib.parse import urljoin

PRODUCT_RE = re.compile(r"/fr/[^/]+_c\d+-g\d+\.html$")  # картки товарів
INTERNAL_HTML_RE = re.compile(r"^https://www\.balitrand\.fr/.*\.html$")

class BalitrandSpider(scrapy.Spider):
    name = "balitrand"
    allowed_domains = ["balitrand.fr"]
    start_urls = [
        "https://www.balitrand.fr/fr/plan-du-site.html",
        "https://www.balitrand.fr/fr/nos-produits.html",
        "https://www.balitrand.fr/",  # на випадок додаткових посилань
    ]

    custom_settings = {
        # рендерити JS там, де потрібно (категорії/листи/товари)
        "PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT": 30000,
    }

    def parse(self, response):
        # 1) зберегти сирий HTML і .txt дзеркало
        self.save_mirror(response)

        # 2) якщо це товар — спарсити структуру
        if PRODUCT_RE.search(response.url):
            yield from self.parse_product(response)

        # 3) продовжити обхід по внутрішніх HTML-лінках
        for href in response.css("a::attr(href)").getall():
            url = response.urljoin(href)
            if INTERNAL_HTML_RE.match(url):
                # додаємо playwright для більш повного контенту на списках
                yield scrapy.Request(
                    url,
                    callback=self.parse,
                    meta={"playwright": True},
                )

        # додатково: якщо на сторінці є посилання "Fiche pdf" — скачати
        for pdf_href in response.xpath("//a[contains(translate(., 'PDF', 'pdf'), 'pdf')]/@href").getall():
            pdf_url = urljoin(response.url, pdf_href)
            if "/product/export_pdf/" in pdf_url:
                yield scrapy.Request(pdf_url, callback=self.save_pdf, meta={"playwright": False})

    def parse_product(self, response):
        # Назва (h1 або видимий заголовок)
        title = (response.css("h1::text, h2::text").get() or "").strip()
        if not title:
            # запасний варіант: найпомітніший <strong>
            title = (response.css("strong::text").get() or "").strip()

        # Текст сторінки — шукаємо ключові поля простими шаблонами
        full_text = " ".join(t.strip() for t in response.css("body *::text").getall() if t.strip())

        def grab(label):
            # бере текст після мітки "Label : value"
            m = re.search(label + r"\s*:\s*([^\n\r|]+)", full_text, flags=re.IGNORECASE)
            return m.group(1).strip() if m else ""

        code = grab(r"Code\s+Balitrand")
        ref  = grab(r"Référence\s+fournisseur")
        price = ""
        mprice = re.search(r"Prix[^:]*:\s*([\d\s\.,]+)\s*€", full_text, flags=re.IGNORECASE)
        if mprice: price = mprice.group(1).strip()

        # Бренд — часто дублюється як окремий рядок навколо назви
        # спробуємо взяти слово(а) великими літерами поблизу
        brand = ""
        for b in response.xpath("//a[contains(@href,'/fr/')]/text()").getall():
            bt = b.strip()
            if bt.isupper() and 2 <= len(bt) <= 20:
                brand = bt; break

        # Breadcrumbs (крихти навігації)
        breadcrumbs = " > ".join([t.strip() for t in response.xpath("//a[contains(.,'Accueil')]/following::a/text()").getall()][:6])

        # PDF-лінк, якщо є
        pdf_url = response.xpath("//a[contains(translate(., 'PDF', 'pdf'), 'pdf')]/@href").get()
        if pdf_url: pdf_url = urljoin(response.url, pdf_url)

        yield {
            "url": response.url,
            "title": title,
            "code_balitrand": code,
            "ref_fournisseur": ref,
            "price_eur": price,
            "brand": brand,
            "breadcrumbs": breadcrumbs,
            "pdf_url": pdf_url,
        }

    # --- helpers ---
    def save_mirror(self, response):
        # Будуємо локальний шлях mirror/<url_path>.html і mirror/<url_path>.txt
        url_path = response.url.replace("https://www.balitrand.fr", "").lstrip("/")
        if not url_path or url_path.endswith("/"):
            url_path += "index.html"
        out_html = pathlib.Path("mirror") / url_path
        out_txt  = out_html.with_suffix(".txt")

        out_html.parent.mkdir(parents=True, exist_ok=True)
        out_html.write_bytes(response.body)

        # збережемо «плоский» текст
        text = "\n".join([t.strip() for t in response.css("body *::text").getall() if t.strip()])
        out_txt.write_text(text, encoding="utf-8")

    def save_pdf(self, response):
        # Ім’я файлу — з останнього сегмента або коду статті з URL
        last = response.url.rstrip("/").split("/")[-1]
        name = last if last.lower().endswith(".pdf") else (last + ".pdf")
        out = pathlib.Path("mirror") / "pdf" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(response.body)
