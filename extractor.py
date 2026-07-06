from pathlib import Path


def extract_text(path):
    path = Path(path)
    suffix = path.suffix.lower()

    try:
        if suffix == ".pptx":
            return extract_pptx(path)
        if suffix == ".pdf":
            return extract_pdf(path)
        if suffix == ".docx":
            return extract_docx(path)
        if suffix in [".txt", ".md"]:
            return extract_txt_md(path)
    except Exception:
        return []

    return []


def extract_pptx(path):
    from pptx import Presentation

    presentation = Presentation(path)
    pages = []
    for index, slide in enumerate(presentation.slides, start=1):
        texts = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text:
                texts.append(shape.text)
        pages.append({"page": index, "text": "\n".join(texts)})
    return pages


def extract_pdf(path):
    import fitz

    pages = []
    with fitz.open(path) as document:
        for index, page in enumerate(document, start=1):
            pages.append({"page": index, "text": page.get_text()})
    return pages


def extract_docx(path):
    from docx import Document

    document = Document(path)
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    return [{"page": 1, "text": text}]


def extract_txt_md(path):
    text = path.read_text(encoding="utf-8", errors="ignore")
    return [{"page": 1, "text": text}]