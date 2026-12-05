"""스크립트 공용: 학교 사이트 요청과 HTML -> 텍스트 변환 (외부 파서 없이 표준 라이브러리만)."""
import html
import re

import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (team3 data loader)"}
TIMEOUT = 20


def fetch(url: str, params: dict | None = None) -> str:
    r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = r.apparent_encoding if r.encoding in (None, "ISO-8859-1") else r.encoding
    return r.text


def div_inner(page: str, marker: str) -> str:
    """marker(예: 'class="fr-view"')가 붙은 <div>의 안쪽 HTML. 안에 표·div가 중첩돼도 짝을 맞춰 자른다."""
    at = page.find(marker)
    if at < 0:
        raise ValueError(f"{marker} 를 찾지 못함 (페이지 구조가 바뀌었을 수 있음)")
    open_at = page.rfind("<div", 0, at)
    pos, depth = page.find(">", at) + 1, 1
    begin = pos
    for m in re.finditer(r"(?i)<(/?)div\b", page[pos:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return page[begin: pos + m.start()]
    if open_at < 0:
        raise ValueError("div 짝이 맞지 않음")
    return page[begin:]


def to_text(fragment: str) -> str:
    """태그를 지우고 문단 경계(<p>, <br>, <li> 등)는 줄바꿈으로 남긴다."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", fragment)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)<p\b[^>]*>(.*?)</p>\s*(?=</t[dh]>)", r"\1", s)   # 표 칸 안 문단은 줄을 바꾸지 않음
    s = re.sub(r"(?i)</t[dh]>", " | ", s)
    s = re.sub(r"(?i)</(p|div|li|tr|h\d|dd|dt)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in s.splitlines()]
    out, blank = [], False
    for line in lines:
        if line:
            out.append(line)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()
