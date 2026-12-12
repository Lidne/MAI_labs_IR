"""Основной английский текст HTML-статей MDPI/Frontiers; без abstract/refs."""
from copy import deepcopy
import hashlib
import re
from urllib.parse import unquote

from bs4 import BeautifulSoup

FRONTIERS_FAMILIES = {"fimmu", "fmicb", "fcell", "fphys", "fnins", "fmed", "fonc", "fgene", "fcimb", "fnut"}
WORD_PATTERN = re.compile(r"\b[A-Za-z]+(?:[-'][A-Za-z]+)*\b")
ALLOWED_TYPES = {"article", "review", "systematic review", "communication", "case report", "protocol",
                 "original research", "methods", "mini review", "clinical trial", "study protocol",
                 "technology and code", "brief research report"}
SERVICE_HEADINGS = ("statements", "references", "bibliography", "funding", "acknowledgment", "acknowledgement",
                    "author contribution", "authors' contribution", "conflict of interest", "conflicts of interest",
                    "declaration of", "data availability", "data accessibility", "institutional review board",
                    "informed consent", "supplementary material", "supplemental material", "appendix", "appendices",
                    "summary", "abbreviations", "publisher's note", "publisher’s note", "ethics statement")
BIO_CUES = ("cell", "protein", "gene", "genetic", "genom", "dna", "rna", "immun", "neuro", "cancer", "tumor",
            "metabol", "tissue", "patient", "microb", "bacter", "virus", "viral", "enzyme", "biolog", "disease",
            "adipogen", "spermat", "organism", "diabet", "therap", "pharmac", "receptor")


def normalize_doi(value):
    value = unquote((value or "").strip()).lower()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", value)
    value = value.rstrip(".")
    return value if re.fullmatch(r"10\.[0-9]{4,9}/[^\s<>]+", value) else None


def meta(soup, name):
    node = soup.find("meta", attrs={"name": name})
    return " ".join(node.get("content", "").split()) if node else ""


def heading_text(node):
    heading = node if node.name in ("h1", "h2", "h3", "h4", "h5", "h6") else node.find(["h1", "h2", "h3", "h4", "h5", "h6"])
    value = heading.get_text(" ", strip=True) if heading else ""
    value = re.sub(r"^\s*(?:[0-9]+(?:\.[0-9]+)*[.)]?|[IVX]+[.)])\s+", "", value)
    return " ".join(value.split()).lower()


def service_heading(value):
    return any(value == prefix or value.startswith(prefix + "s") or value.startswith(prefix + ":") or value.startswith(prefix + " ")
               for prefix in SERVICE_HEADINGS)


def visible_section(node):
    copied = deepcopy(node)
    for unwanted in copied.select("script,style,figure,table,.ArticleFigure,.ArticleTable,[class*='html-fig'],[class*='html-table'],[class*='html-caption']"):
        unwanted.decompose()
    for statement in list(copied.select("[class*='Statement__']")):
        statement.decompose()
    for heading in list(copied.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])):
        if not heading.parent or copied not in heading.parents or not service_heading(heading_text(heading)):
            continue
        level = int(heading.name[1])
        stop = next((other for other in heading.find_all_next(["h1", "h2", "h3", "h4", "h5", "h6"])
                     if int(other.name[1]) <= level), None)
        # A Methods/Ethics subsection can precede further scientific methods.
        # Remove only this subsection; never truncate later Results/Discussion.
        protected = {id(parent) for parent in stop.parents} if stop else set()
        removal = [heading]
        for descendant in heading.next_elements:
            if descendant is stop:
                break
            removal.append(descendant)
        for descendant in reversed(removal):
            if id(descendant) not in protected:
                descendant.extract()
    # Add paragraph breaks only at block boundaries, preserving inline hyphens.
    for block in copied.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "div"]):
        block.append("\n")
    text = "\n".join(" ".join(line.split()) for line in copied.get_text("", strip=False).splitlines() if line.strip())
    return text


def mdpi_sections(soup, legacy=False):
    containers = soup.select("article #article-contents")
    if not legacy and len(containers) == 1:
        container = containers[0]
        sections = []
        for child in container.children:
            if child.name == "section":
                sections.append(child)
            elif child.name == "div":
                sections.extend(child.find_all("section", recursive=False))
        if sections:
            return sections
    return [node for node in soup.select('article section[id^="sec"]')
            if not any(parent.name == "section" and parent.get("id", "").startswith("sec") for parent in node.parents)]


def extract_biomed(raw_html, source, *, legacy=False, soup=None):
    if soup is None:
        soup = BeautifulSoup(raw_html, "html.parser")
    doi = normalize_doi(meta(soup, "citation_doi"))
    title = meta(soup, "citation_title")
    journal = meta(soup, "citation_journal_title")
    article_type = meta(soup, "citation_article_type") or meta(soup, "dc.type") or meta(soup, "prism.section")
    language_raw = meta(soup, "citation_language")
    language = "en" if language_raw.lower() in ("en", "english", "en-us", "en-gb") else language_raw.lower()
    metadata = {"doi": doi, "journal": journal, "article_type": article_type, "language": language,
                "published_at_raw": meta(soup, "citation_publication_date") or meta(soup, "citation_online_date") or None}
    def rejected(reason):
        return {**metadata, "reason": reason}
    if not doi or not title or not journal or not article_type:
        return rejected("invalid_metadata")
    if language != "en":
        return rejected("not_english")
    kind = " ".join(article_type.lower().replace("-", " ").split())
    if re.match(r"^(?:retract|correction|corrigendum|erratum|withdraw|expression of concern)", kind) or re.match(r"^(?:retraction|retracted|correction|corrigendum|erratum)\b", title, re.I):
        return rejected("retracted_or_correction")
    if kind not in ALLOWED_TYPES:
        return rejected("not_research_article")
    h1 = soup.find("h1")
    if h1 is None or not h1.get_text(" ", strip=True):
        return rejected("parse_failed")
    citation_title_raw = title
    title = " ".join(h1.get_text(" ", strip=True).split())
    blocks = []
    section_names = []
    if source == "mdpi":
        if not doi.startswith("10.3390/ijms") or journal.lower() != "international journal of molecular sciences":
            return rejected("out_of_scope")
        sections = mdpi_sections(soup, legacy)
        if not sections:
            return rejected("parse_failed")
        for section in sections:
            name = heading_text(section)
            if not name:
                return rejected("parse_failed")
            if name == "abstract":
                continue
            if service_heading(name):
                break
            blocks.append(visible_section(section))
            section_names.append(name)
    elif source == "frontiers":
        match = re.fullmatch(r"10\.3389/([a-z]+)\.[0-9]{4}\.[0-9]+", doi)
        if not match or match.group(1) not in FRONTIERS_FAMILIES or not journal.lower().startswith("frontiers in "):
            return rejected("out_of_scope")
        containers = soup.select(".ArticleContent")
        if len(containers) != 1:
            return rejected("parse_failed")
        found_boundary = False
        for node in containers[0].children:
            if not getattr(node, "name", None):
                continue
            name = heading_text(node)
            if name == "abstract":
                continue
            if service_heading(name):
                found_boundary = True
                break
            if not name and not blocks:
                if node.get_text(" ", strip=True):
                    return rejected("parse_failed")
                continue
            blocks.append(visible_section(node))
            if name:
                section_names.append(name)
        if not found_boundary:
            return rejected("parse_failed")
    else:
        return rejected("unknown_source")
    body = "\n".join(block for block in blocks if block)
    if not body:
        return rejected("empty_text")
    if "\0" in body + title:
        return rejected("nul_field")
    top_text = " ".join((title, meta(soup, "citation_keywords"), " ".join(node.get("content", "") for node in soup.find_all("meta", attrs={"name": "dc.subject"})), body[:4000])).lower()
    cues = sorted({cue for cue in BIO_CUES if re.search(r"\bgenes?\b" if cue == "gene" else r"\b" + cue, top_text)})
    if source == "mdpi" and len(cues) < 2:
        return rejected("out_of_topic")
    return {**metadata, "title": title, "body": body, "text": title + "\n" + body,
            "citation_title_raw": citation_title_raw,
            "word_count": len(WORD_PATTERN.findall(body)), "body_sections": section_names,
            "topic_evidence": cues, "author_raw": meta(soup, "citation_author") or None,
            "text_sha256": hashlib.sha256(" ".join(body.split()).encode("utf-8")).hexdigest()}
