"""Acquire the public English catalog and convert article bodies only."""
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from markdownify import MarkdownConverter
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ORIGIN = "https://support.optisigns.com"
ENDPOINT = ORIGIN + "/api/v2/help_center/en-us/articles.json"
YOUTUBE = 360051014713
QUESTION = "How do I add a YouTube video?"


@dataclass(frozen=True)
class Document:
    id: int
    text: str

    @property
    def digest(self):
        return hashlib.sha256(self.text.encode()).hexdigest()


def catalog(get=None):
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    get = get or session.get
    url = ENDPOINT + "?per_page=100&sort_by=updated_at&sort_order=desc"
    articles = {}
    count = None
    page = 1
    while url:
        if url.split("?")[0] != ENDPOINT or page > 100:
            raise ValueError("unexpected pagination")
        response = get(url, timeout=(10, 45), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if count is None:
            count = data["count"]
        if data["page"] != page or count != data["count"] or not data["articles"]:
            raise ValueError("inconsistent page")
        for row in data["articles"]:
            key = row["id"]
            if type(key) is not int or key <= 0 or key in articles:
                raise ValueError("invalid or duplicate article ID")
            articles[key] = row
        page += 1
        url = data["next_page"]
    if len(articles) != count or count < 30 or YOUTUBE not in articles:
        raise ValueError("incomplete source catalog")
    return articles


def normalize(row):
    key, url, title = row["id"], row["html_url"], row["title"].strip()
    if (not re.fullmatch(re.escape(ORIGIN) + rf"/hc/en-us/articles/{key}(?:-[^\s/?#]+)?", url)
            or not title or "\n" in title or row["locale"] != "en-us"
            or row["draft"] is not False or not row["updated_at"] or not row["body"]):
        raise ValueError(f"invalid metadata or body for {key}")
    soup = BeautifulSoup(row["body"], "html.parser")
    for tag in soup.select("script, style, nav, footer, .advertisement, [hidden]"):
        tag.decompose()
    for tag in soup.select("iframe[src], video[src]"):
        tag.name = "a"
        tag["href"] = tag["src"]
        tag.string = tag.get("title") or "Watch video"
    for tag in soup.select("a[href], img[src]"):
        attr = "href" if tag.name == "a" else "src"
        target = urljoin(url, tag[attr].strip())
        if urlsplit(target).scheme not in ("https", "http", "mailto", "tel"):
            del tag[attr]
            continue
        tag[attr] = target.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
        if tag.name == "a" and not tag.get_text(strip=True) and not tag.img:
            tag.string = target
    for tag in soup.select("table"):
        if len(tag.find_all("tr")) == 1 and len(tag.find_all("td")) == 1:
            tag.name = "blockquote"
            for child in tag.select("tr, tbody, td"):
                child.unwrap()
    for br in soup.select("pre br"):
        br.replace_with("\n")
    converter = MarkdownConverter(heading_style="ATX", bullets="-", table_infer_header=True,
                                  keep_inline_images_in={img.parent.name for img in soup.select("img")})
    body = converter.convert_soup(soup).strip()
    plain = soup.get_text(" ", strip=True)
    # Shortest initial guide had 112 words. Reject stubs and major conversion loss.
    words = re.findall(r"\w+", plain.casefold())
    output_words = set(re.findall(r"\w+", body.casefold()))
    if (len(words) < 30 or "\x00" in body or "\ufffd" in body
            or sum(w in output_words for w in words) < 0.95 * len(words)
            or any(t.get_text().strip() not in body for t in soup.select("pre"))
            or any(img["src"] not in body for img in soup.select("img[src]"))
            or any(a["href"] not in body for a in soup.select("a[href]") if a.get_text(strip=True))):
        raise ValueError(f"insufficient article text for {key}")
    return Document(key, f"# {title}\n\nArticle URL: {url}\n\n{body}\n")

