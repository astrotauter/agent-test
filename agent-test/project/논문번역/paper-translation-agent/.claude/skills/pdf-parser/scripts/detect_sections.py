#!/usr/bin/env python3
"""
논문 섹션 경계 감지 스크립트.
layout_map.json을 기반으로 섹션 목록과 텍스트 청크를 추출합니다.
섹션 감지 실패 시 5페이지 묶음 fallback을 사용합니다.

사용법:
    python detect_sections.py <layout_map.json> [output_dir]
"""

import sys
import json
import re
from pathlib import Path

# 학술 논문 섹션 헤딩 패턴
KNOWN_SECTION_PATTERNS = [
    r"^abstract$",
    r"^(1\.?\s+)?introduction",
    r"^\d+(\.\d+)?\s+(related\s+work|background|preliminaries)",
    r"^\d+(\.\d+)?\s+(method|approach|proposed|framework|architecture)",
    r"^\d+(\.\d+)?\s+(experiment|evaluation|results?|analysis)",
    r"^\d+(\.\d+)?\s+(discussion|conclusion|summary|future\s+work)",
    r"^references?$",
    r"^bibliography$",
    r"^acknowledgment",
    r"^appendix",
]

NO_TRANSLATE_PATTERNS = [
    r"^references?$",
    r"^bibliography$",
]

ABSTRACT_PATTERNS = [r"^abstract$"]


def is_section_heading(text: str, font_size: float, block_type: str) -> bool:
    """텍스트가 섹션 헤딩인지 판별합니다."""
    if block_type not in ("heading", "subheading"):
        return False
    if font_size < 9.5 or not text.strip():
        return False

    text_lower = text.strip().lower()

    # 번호로 시작하는 섹션 (예: "1 Introduction", "2.1 Methods")
    if re.match(r"^\d+(\.\d+)?\s+\w", text_lower):
        return True

    # 알려진 섹션 패턴
    for pattern in KNOWN_SECTION_PATTERNS:
        if re.match(pattern, text_lower):
            return True

    # 모두 대문자이고 적절한 길이인 경우 (예: "ABSTRACT", "INTRODUCTION")
    if text.isupper() and 3 < len(text.strip()) < 40:
        return True

    return False


def make_section_id(title: str, idx: int) -> str:
    """섹션 ID를 생성합니다."""
    title_lower = title.strip().lower()
    for pattern in ABSTRACT_PATTERNS:
        if re.match(pattern, title_lower):
            return "section_abstract"
    return f"section_{idx}"


def is_no_translate(title: str) -> bool:
    """번역 제외 섹션인지 확인합니다."""
    title_lower = title.strip().lower()
    return any(re.match(p, title_lower) for p in NO_TRANSLATE_PATTERNS)


def extract_sections(layout_map: dict) -> dict:
    """레이아웃 맵에서 섹션 목록을 추출합니다."""
    sections = []
    current_section = None
    section_idx = 0

    for page in layout_map["pages"]:
        page_num = page["page_num"]

        for block in page["text_blocks"]:
            text = block["text"].strip()
            font_size = block.get("font_size", 10)
            block_type = block.get("block_type", "body")

            if is_section_heading(text, font_size, block_type):
                if current_section:
                    sections.append(current_section)

                section_idx += 1
                section_id = make_section_id(text, section_idx)

                current_section = {
                    "id": section_id,
                    "title": text,
                    "start_page": page_num,
                    "end_page": page_num,
                    "page_range": [page_num, page_num],
                    "is_translatable": not is_no_translate(text),
                    "text_chunks": [],
                }

            elif current_section and block_type in ("body", "subheading", "caption"):
                current_section["end_page"] = page_num
                current_section["page_range"][1] = page_num

                chunk_id = len(current_section["text_chunks"])
                current_section["text_chunks"].append({
                    "chunk_id": chunk_id,
                    "text": text,
                    "page": page_num,
                    "bbox": block.get("bbox", {}),
                    "block_type": block_type,
                })

    if current_section:
        sections.append(current_section)

    # 섹션 감지 실패 시 5페이지 묶음 fallback
    if len(sections) < 2:
        print("[WARN] 섹션 감지 실패 - 5페이지 묶음 fallback 사용")
        sections = _page_chunk_fallback(layout_map, chunk_size=5)

    return {
        "source_pdf": layout_map.get("source_pdf", ""),
        "total_sections": len(sections),
        "sections": sections,
    }


def _page_chunk_fallback(layout_map: dict, chunk_size: int = 5) -> list:
    """섹션 감지 실패 시 N페이지 묶음으로 분할합니다."""
    total_pages = layout_map["total_pages"]
    pages_by_num = {p["page_num"]: p for p in layout_map["pages"]}
    sections = []

    for start in range(1, total_pages + 1, chunk_size):
        end = min(start + chunk_size - 1, total_pages)
        chunk_idx = (start - 1) // chunk_size + 1

        text_chunks = []
        chunk_id = 0
        for pnum in range(start, end + 1):
            page = pages_by_num.get(pnum, {})
            for block in page.get("text_blocks", []):
                if block.get("block_type") in ("body", "heading", "subheading", "caption"):
                    text_chunks.append({
                        "chunk_id": chunk_id,
                        "text": block["text"],
                        "page": pnum,
                        "bbox": block.get("bbox", {}),
                        "block_type": block.get("block_type", "body"),
                    })
                    chunk_id += 1

        sections.append({
            "id": f"section_{chunk_idx}",
            "title": f"Pages {start}–{end}",
            "start_page": start,
            "end_page": end,
            "page_range": [start, end],
            "is_translatable": True,
            "text_chunks": text_chunks,
        })

    return sections


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python detect_sections.py <layout_map.json> [output_dir]")
        sys.exit(1)

    input_path = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "output"
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    try:
        with open(input_path, "r", encoding="utf-8") as f:
            layout_map = json.load(f)

        section_list = extract_sections(layout_map)

        output_file = output_path / "section_list.json"
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(section_list, f, ensure_ascii=False, indent=2)

        print(f"[DONE] section_list.json 생성: {output_file}")
        print(f"  총 섹션: {section_list['total_sections']}")
        for s in section_list["sections"]:
            flag = "번역" if s["is_translatable"] else "원문유지"
            print(f"  - [{flag}] {s['title']} (p{s['page_range'][0]}-{s['page_range'][1]}, "
                  f"청크 {len(s['text_chunks'])}개)")

    except Exception as e:
        print(f"[ERROR] 섹션 감지 실패: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
