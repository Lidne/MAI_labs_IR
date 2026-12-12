"""Адаптеры HTML и правила отбора корпуса; не продуктовый токенизатор."""
import hashlib
import re
from copy import deepcopy
from xml.etree import ElementTree
from bs4 import BeautifulSoup

EXTRACTION_VERSION = "biomed-html-v6"
LEGACY_EXTRACTION_VERSION = "biomed-html-v5"
SYNTHETIC_SOURCE = "synthetic-biomed"


def word_count(text):
    return len(re.findall(r"[A-Za-zА-Яа-яЁё]+", text))


def extract(raw_html, source, extraction_version=EXTRACTION_VERSION, *, soup=None):
    if source == SYNTHETIC_SOURCE:
        from biomed_extract import WORD_PATTERN

        try:
            article = ElementTree.fromstring(raw_html)
        except ElementTree.ParseError:
            return {"reason": "parse_failed"}
        title = " ".join((article.findtext("h1") or "").split())
        body = "\n".join(" ".join((paragraph.text or "").split()) for paragraph in article.findall("p"))
        if article.tag != "article" or not title or not body.strip():
            return {"reason": "empty_text"}
        return {"title": title, "body": body, "text": title + "\n" + body,
                "word_count": len(WORD_PATTERN.findall(body)), "language": "en",
                "article_type": "synthetic", "text_sha256": hashlib.sha256(" ".join(body.split()).encode()).hexdigest()}
    if source in ("mdpi", "frontiers"):
        from biomed_extract import extract_biomed
        return extract_biomed(raw_html, source, legacy=extraction_version == LEGACY_EXTRACTION_VERSION, soup=soup)
    if source in ("habr", "elementy"):
        from expanded_extract import extract_expanded
        return extract_expanded(raw_html, source)
    soup = BeautifulSoup(raw_html, "html.parser")
    if source == "novosti_kosmonavtiki":
        heading = soup.select_one("h1.post-title")
        body = soup.select_one('.post-content[itemprop="articleBody"]')
    elif source == "in_space":
        heading = soup.select_one("h1")
        body = soup.select_one(".content-news")
        # Static service pages reuse .content-news; dated publication metadata
        # is required as an independent structural check.
        if soup.select_one(".post-date") is None:
            return {"reason": "not_article"}
    elif source == "astronet":
        if any(re.search(r"/db/msg/[0-9]+/(?:page[0-9]+|index)\.html(?:#.*)?$", node.get("href", ""))
               for node in soup.select("#content a[href]")):
            return {"reason": "multipart_unsupported"}
        heading = soup.select_one("h1")
        # Only explicit article containers are accepted; #content also contains menus.
        body = soup.select_one('[itemprop="articleBody"], .article-body, .msg-body')
        if body is None:
            # Verified legacy template: publication heading is a direct child of
            # #content, followed by body siblings, ending before keyword metadata.
            legacy = soup.select_one('#content > font[size="+1"]')
            if legacy and legacy.find("b"):
                collected = []
                boundary = False
                for sibling in legacy.next_siblings:
                    classes = sibling.get("class", []) if getattr(sibling, "attrs", None) else []
                    if "cleardiv" in classes or "rating" in classes:
                        boundary = True
                        break
                    collected.append(sibling)
                if boundary:
                    heading = legacy.find("b")
                    body = soup.new_tag("article")
                    for sibling in collected:
                        body.append(deepcopy(sibling))
    elif source.startswith("fixture"):
        heading, body = soup.select_one("h1"), soup.select_one("article")
    else:
        return {"reason": "unknown_source"}
    if heading is None or body is None:
        return {"reason": "parse_failed"}
    title = " ".join(heading.stripped_strings)
    author_node = soup.select_one('meta[itemprop="author"]')
    author_raw = author_node.get("content") if author_node else None
    if source == "novosti_kosmonavtiki":
        for paragraph in body.find_all("p"):
            if re.fullmatch(r"Автор:\s*[^\n]+", paragraph.get_text(" ", strip=True)):
                paragraph.decompose()
    for node in body.select("script,style,nav,footer,form,aside,.comments,.related,.advertisement,.post-views,.rating,.discussion_link"):
        node.decompose()
    nested_heading = body.find("h1")
    if nested_heading:
        nested_heading.decompose()
    text = "\n".join(" ".join(part.split()) for part in body.get_text("\n").splitlines() if part.strip())
    if not title or not text:
        return {"reason": "empty_text"}
    russian_letters = len(re.findall(r"[А-Яа-яЁё]", text))
    latin_letters = len(re.findall(r"[A-Za-z]", text))
    if russian_letters < latin_letters:
        return {"reason": "not_russian"}
    if "\0" in title + text:
        return {"reason": "nul_field"}
    normalized = " ".join(text.split())
    date_node = soup.select_one('meta[itemprop="datePublished"], .post-date')
    date_raw = date_node.get("content") or date_node.get_text(" ", strip=True) if date_node else None
    if date_raw is None and source == "astronet":
        date_header = soup.select_one('#content > font[size="+1"] small')
        match = re.search(r"\b\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}\b", date_header.get_text(" ", strip=True) if date_header else "")
        date_raw = match.group(0) if match else None
    return {"title": title, "body": text, "text": title + "\n" + text,
            "word_count": word_count(text),
            "published_at_raw": date_raw,
            "author_raw": author_raw,
            "text_sha256": hashlib.sha256(normalized.encode("utf-8")).hexdigest()}
