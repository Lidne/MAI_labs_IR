"""Строгие адаптеры дополнительно согласованных Хабра и Элементов."""
import hashlib
import re
from bs4 import BeautifulSoup


def extract_expanded(raw_html, source):
    soup = BeautifulSoup(raw_html, "html.parser")
    author_raw = published_at_raw = None
    if source == "habr":
        heading = soup.select_one("h1.tm-title_h1")
        bodies = soup.select(".article-formatted-body")
        body = bodies[0] if len(bodies) == 1 else None
        hubs = {node.get("href", "") for node in soup.select("a.tm-publication-hub__link[href]")}
        if not hubs.intersection({"/ru/hubs/space/", "/ru/hubs/astronomy/"}):
            return {"reason": "out_of_topic"}
        date = soup.select_one("time[datetime]")
        published_at_raw = date.get("datetime") if date else None
        author = soup.select_one(".tm-user-info__username")
        author_raw = author.get_text(" ", strip=True) if author else None
    elif source == "elementy":
        heading = soup.select_one(".itemhead h1")
        bodies = soup.select(".itemblock > .memo")
        body = bodies[0] if len(bodies) == 1 else None
        kind = soup.select_one('meta[property="og:type"]')
        if kind is None or kind.get("content") != "article":
            return {"reason": "not_article"}
        topics = {node.get("content", "").lower().replace("ё", "е") for node in soup.select('meta[property="article:tag"]')}
        allowed_topics = {"астрономия", "астрофизика", "космос", "космология", "экзопланеты", "черные дыры", "солнечная система"}
        if not topics.intersection(allowed_topics):
            return {"reason": "out_of_topic"}
        date = soup.select_one(".itemhead .date")
        published_at_raw = date.get_text(" ", strip=True) if date else None
        author = body.select_one("h2.tnews") if body else None
        if author:
            author_raw = author.get_text(" ", strip=True)
            author.decompose()
    else:
        return {"reason": "unknown_source"}
    if heading is None or body is None:
        return {"reason": "parse_failed"}
    title = " ".join(heading.stripped_strings)
    # Elementy .comment inside .memo is a figure caption, not the discussion.
    # The discussion is a sibling #forum_block outside the selected .memo.
    for node in body.select("script,style,nav,form,aside,.tm-article-block__comments,#forum_block,.forum,.related,.advertisement"):
        node.decompose()
    text = "\n".join(" ".join(line.split()) for line in body.get_text("\n").splitlines() if line.strip())
    if not title or not text:
        return {"reason": "empty_text"}
    if "\0" in title + text:
        return {"reason": "nul_field"}
    if len(re.findall(r"[А-Яа-яЁё]", text)) < len(re.findall(r"[A-Za-z]", text)):
        return {"reason": "not_russian"}
    return {"title": title, "body": text, "text": title + "\n" + text,
            "word_count": len(re.findall(r"[A-Za-zА-Яа-яЁё]+", text)),
            "published_at_raw": published_at_raw, "author_raw": author_raw,
            "text_sha256": hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()}
