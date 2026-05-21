#!/usr/bin/env python3
"""
PDF 합성 스크립트.
번역된 섹션과 에셋을 결합하여 최종 한국어 PDF를 생성합니다.
ReportLab으로 전체 재흐름(full reflow) 방식으로 조판합니다.

사용법:
    python compose_pdf.py [output_dir]
"""

import sys
import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT, TA_CENTER
from reportlab.platypus import (
    Paragraph,
    Spacer,
    Image as RLImage,
    FrameBreak,
)
from reportlab.platypus.frames import Frame
from reportlab.platypus.doctemplate import BaseDocTemplate, PageTemplate
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# 나눔고딕 폰트 후보 경로 (OS별)
NANUM_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/nanum/NanumGothic.ttf",
    "C:/Windows/Fonts/NanumGothic.ttf",
    "C:/Windows/Fonts/malgun.ttf",  # 맑은고딕 fallback
    Path.home() / ".fonts" / "NanumGothic.ttf",
]


def register_korean_font() -> str:
    """한국어 폰트를 등록하고 폰트명을 반환합니다."""
    for font_path in NANUM_FONT_CANDIDATES:
        path = Path(font_path)
        if path.exists():
            try:
                pdfmetrics.registerFont(TTFont("NanumGothic", str(path)))
                print(f"[INFO] 폰트 등록: {path}")
                return "NanumGothic"
            except Exception as e:
                print(f"[WARN] 폰트 등록 실패 ({path}): {e}")

    print("[WARN] 한국어 폰트를 찾지 못했습니다. Helvetica로 대체됩니다.")
    return "Helvetica"


def build_styles(font_name: str) -> dict:
    """단락 스타일을 정의합니다."""
    return {
        "title": ParagraphStyle(
            "Title", fontName=font_name, fontSize=16, leading=22,
            spaceAfter=14, alignment=TA_CENTER,
        ),
        "heading1": ParagraphStyle(
            "Heading1", fontName=font_name, fontSize=13, leading=17,
            spaceBefore=14, spaceAfter=6, alignment=TA_LEFT,
        ),
        "heading2": ParagraphStyle(
            "Heading2", fontName=font_name, fontSize=11, leading=15,
            spaceBefore=8, spaceAfter=4, alignment=TA_LEFT,
        ),
        "body": ParagraphStyle(
            "Body", fontName=font_name, fontSize=10, leading=20,
            spaceBefore=4, spaceAfter=10, alignment=TA_JUSTIFY,
        ),
        "abstract": ParagraphStyle(
            "Abstract", fontName=font_name, fontSize=10, leading=20,
            spaceBefore=5, spaceAfter=10,
            leftIndent=18, rightIndent=18, alignment=TA_JUSTIFY,
        ),
        "caption": ParagraphStyle(
            "Caption", fontName=font_name, fontSize=9, leading=12,
            spaceBefore=4, spaceAfter=8, alignment=TA_CENTER,
        ),
    }


class MultiColumnDoc(BaseDocTemplate):
    """1단 또는 2단 레이아웃을 지원하는 문서 템플릿."""

    def __init__(self, filename: str, num_cols: int = 1, **kwargs):
        super().__init__(filename, **kwargs)
        self.num_cols = num_cols
        self._build_page_template()

    def _build_page_template(self):
        pw, ph = self.pagesize
        lm = rm = tm = bm = 50
        body_w = pw - lm - rm
        body_h = ph - tm - bm

        if self.num_cols == 2:
            gutter = 14
            col_w = (body_w - gutter) / 2
            frames = [
                Frame(lm, bm, col_w, body_h, id="col1"),
                Frame(lm + col_w + gutter, bm, col_w, body_h, id="col2"),
            ]
        else:
            frames = [Frame(lm, bm, body_w, body_h, id="single")]

        self.addPageTemplates([PageTemplate(id="main", frames=frames)])


def load_translated_sections(sections_dir: Path) -> dict:
    """번역된 섹션 JSON 파일을 모두 로드합니다."""
    result = {}
    if not sections_dir.exists():
        return result
    for path in sorted(sections_dir.glob("*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            result[data["section_id"]] = data
        except Exception as e:
            print(f"[WARN] 섹션 파일 로드 실패 ({path.name}): {e}")
    return result


def image_dimensions(img_path: Path, max_w: float, max_h: float = 380.0) -> tuple:
    """이미지를 max_w × max_h 안에 맞게 축소한 크기를 반환합니다."""
    try:
        from PIL import Image as PILImage
        with PILImage.open(img_path) as im:
            w, h = im.size
        scale = min(max_w / w, max_h / h, 1.0)
        return w * scale, h * scale
    except Exception:
        return max_w * 0.85, 200.0


def build_story(
    section_list: dict,
    translated_sections: dict,
    asset_manifest: dict,
    output_path: Path,
    styles: dict,
    col_width: float,
) -> list:
    """PDF에 넣을 플로어블 스토리를 생성합니다."""
    story = []

    # 에셋을 페이지 번호로 인덱싱 (이미 삽입된 에셋은 제거)
    assets_by_page: dict[int, list] = {}
    for asset in asset_manifest.get("assets", []):
        if asset["status"] == "ok":
            assets_by_page.setdefault(asset["source_page"], []).append(asset)

    def flush_assets(page_num: int):
        """특정 페이지의 에셋을 스토리에 삽입합니다."""
        for asset in assets_by_page.pop(page_num, []):
            img_path = output_path / asset["file_path"]
            if not img_path.exists():
                continue
            w, h = image_dimensions(img_path, col_width * 0.92)
            story.append(Spacer(1, 6))
            story.append(RLImage(str(img_path), width=w, height=h))
            if asset.get("caption"):
                story.append(Paragraph(asset["caption"], styles["caption"]))
            story.append(Spacer(1, 6))

    for section in section_list.get("sections", []):
        sec_id = section["id"]
        is_abstract = sec_id == "section_abstract"
        is_translatable = section.get("is_translatable", True)
        body_style = styles["abstract"] if is_abstract else styles["body"]

        # 섹션 제목
        story.append(Paragraph(section["title"], styles["heading1"]))

        translated = translated_sections.get(sec_id)

        if not is_translatable:
            # References 등: 원문 유지
            for chunk in section.get("text_chunks", []):
                story.append(Paragraph(chunk["text"], styles["body"]))
                flush_assets(chunk.get("page", 0))
        elif translated:
            # 번역 텍스트 삽입
            for chunk in translated.get("translated_chunks", []):
                text = chunk.get("translated") or chunk.get("original", "")
                if text.strip():
                    story.append(Paragraph(text, body_style))
                flush_assets(chunk.get("page", 0))
        else:
            # 번역 파일 없음: 원문 + 경고
            for chunk in section.get("text_chunks", []):
                story.append(Paragraph(f"[미번역] {chunk['text']}", styles["body"]))
                flush_assets(chunk.get("page", 0))

        story.append(Spacer(1, 16))

    # 남은 에셋 추가
    for page_assets in assets_by_page.values():
        for asset in page_assets:
            img_path = output_path / asset["file_path"]
            if not img_path.exists():
                continue
            w, h = image_dimensions(img_path, col_width * 0.92)
            story.append(RLImage(str(img_path), width=w, height=h))
            if asset.get("caption"):
                story.append(Paragraph(asset["caption"], styles["caption"]))

    return story


def compose_pdf(output_dir: str):
    """최종 번역 PDF를 생성합니다."""
    output_path = Path(output_dir)

    required = [
        output_path / "layout_map.json",
        output_path / "section_list.json",
        output_path / "asset_manifest.json",
    ]
    for req in required:
        if not req.exists():
            print(f"[ERROR] 필수 파일 없음: {req}")
            sys.exit(1)

    with open(output_path / "layout_map.json", "r", encoding="utf-8") as f:
        layout_map = json.load(f)
    with open(output_path / "section_list.json", "r", encoding="utf-8") as f:
        section_list = json.load(f)
    with open(output_path / "asset_manifest.json", "r", encoding="utf-8") as f:
        asset_manifest = json.load(f)

    translated_sections = load_translated_sections(output_path / "translated_sections")

    # 원문의 최빈 단 수 결정
    col_counts = [p.get("num_columns", 1) for p in layout_map["pages"]]
    num_cols = max(set(col_counts), key=col_counts.count) if col_counts else 1
    print(f"[INFO] 단 구조: {num_cols}단 / 번역 섹션: {len(translated_sections)}개")

    font_name = register_korean_font()
    styles = build_styles(font_name)

    # 단 너비 계산 (여백 50pt × 2, 2단이면 gutter 14pt 추가)
    page_w = A4[0]
    body_w = page_w - 100
    col_width = (body_w - 14) / 2 if num_cols == 2 else body_w

    output_pdf = output_path / "translated_paper.pdf"
    doc = MultiColumnDoc(
        str(output_pdf),
        num_cols=num_cols,
        pagesize=A4,
        leftMargin=50, rightMargin=50,
        topMargin=50, bottomMargin=50,
    )

    story = build_story(
        section_list, translated_sections, asset_manifest,
        output_path, styles, col_width,
    )

    doc.build(story)

    size_kb = output_pdf.stat().st_size / 1024
    print(f"[DONE] PDF 생성 완료: {output_pdf} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    _output_dir = sys.argv[1] if len(sys.argv) > 1 else "output"

    try:
        compose_pdf(_output_dir)
    except Exception as e:
        print(f"[ERROR] PDF 생성 실패: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
