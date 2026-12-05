"""DTWD (tps.dtwd.wa.gov.au) unit detail extractor.

Vendors the search/detail-URL logic from tas-parser/dtwdclient.py and adds
extraction of:
  * WA-specific nominal hours (the value the national API lacks),
  * elements + performance criteria (the wording the mapping grid needs),
  * state implementation fields (approved date, field of education, status).

Server-rendered HTML — plain urllib works, no JS, no bot wall.
"""
from __future__ import annotations

import html as _html
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://tps.dtwd.wa.gov.au"
_UA = "Mozilla/5.0"


def _get(url: str) -> str:
    req = Request(url, headers={"User-Agent": _UA})
    with urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _search_html(code: str) -> str:
    url = f"{BASE_URL}/?{urlencode({'Code': code.strip().upper()})}"
    return _get(url)


def _detail_url(search_html: str) -> str:
    patterns = [
        r'href="([^"]*/unit-of-competency/[^"]+)"',
        r'href="([^"]*/module/[^"]+)"',
    ]
    for pat in patterns:
        m = re.search(pat, search_html, re.IGNORECASE)
        if m:
            href = _html.unescape(m.group(1))
            return href if href.startswith("http") else BASE_URL + href
    raise Exception(f"DTWD detail link not found for search page")


def _label_value(html_text: str, label: str) -> str:
    """DTWD uses <strong>Label</strong><div>value</div> in the metadata block."""
    m = re.search(
        r"<strong[^>]*>\s*" + re.escape(label) + r"\s*</strong>\s*<[^>]+>(.*?)</",
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return ""
    return _clean(m.group(1))


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _elements_pcs(html_text: str) -> list[dict]:
    """Parse the Elements and Performance Criteria block.

    Structure: <h6>1. Element title</h6> followed by <ul><li>1.1 PC title</li>...
    """
    # isolate the EPC tab block
    m = re.search(
        r"Elements and Performance Criteria(.*?)(?:</div>\s*<div class=\"tab-pane|Range of Variables|$)",
        html_text,
        re.DOTALL,
    )
    block = m.group(1) if m else html_text

    elements = []
    # split into element chunks by <h6>
    chunks = re.split(r"<h6[^>]*>", block)
    for chunk in chunks[1:]:
        # element title = text before the first <ul>
        em = re.match(r"\s*(\d+)\.\s*(.*?)\s*(?:</h6>|<)", chunk, re.DOTALL)
        if not em:
            continue
        element_no = em.group(1)
        element_title = _clean(chunk[: chunk.find("<ul") if "<ul" in chunk else len(chunk)]).strip()
        # drop the leading "N." if present
        element_title = re.sub(r"^\d+\.\s*", "", element_title).strip()

        pcs = []
        for li in re.findall(r"<li[^>]*>(.*?)</li>", chunk, re.DOTALL):
            lm = re.match(r"\s*(\d+\.\d+)\s*(.*)", li, re.DOTALL)
            if lm:
                pcs.append({"number": lm.group(1), "title": _clean(lm.group(2))})
        elements.append({
            "number": element_no,
            "title": element_title,
            "pcs": pcs,
        })
    return elements


def extract_unit(code: str) -> dict:
    """Scrape one unit's detail from DTWD.

    Returns: {code, title, nominal_hours, approved_date, field_of_education,
              dtwd_status, elements: [{number, title, pcs: [{number, title}]}]}
    """
    code = code.strip().upper()
    detail = _detail_url(_search_html(code))
    html_text = _get(detail)

    title_m = re.search(r"<h4[^>]*>(.*?)</h4>", html_text, re.DOTALL)
    title = _clean(title_m.group(1)) if title_m else ""

    nominal = _label_value(html_text, "Nominal Hours")
    elements = _elements_pcs(html_text)

    return {
        "code": code,
        "title": title,
        "nominal_hours": nominal,
        "approved_date": _label_value(html_text, "Approved Date"),
        "original_release_date": _label_value(html_text, "Original Release Date"),
        "field_of_education": _label_value(html_text, "Field of Education"),
        "dtwd_status": _label_value(html_text, "DTWD Status"),
        "detail_url": detail,
        "element_count": len(elements),
        "pc_count": sum(len(e["pcs"]) for e in elements),
        "elements": elements,
    }


def extract_units(codes: list[str]) -> dict[str, dict]:
    out = {}
    for c in codes:
        try:
            out[c.strip().upper()] = extract_unit(c)
        except Exception as e:  # noqa: BLE001
            out[c.strip().upper()] = {"code": c.strip().upper(), "error": str(e)}
    return out
