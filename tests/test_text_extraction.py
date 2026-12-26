import errno
import os
import sqlite3
import zipfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from campus import local_database, text_extraction
from campus.models import Assignment, Material


def make_pdf(*pages: str) -> bytes:
    """Minimal PDF, with one line of text per page."""
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        drawing = f"BT /F1 8 Tf 20 700 Td ({text}) Tj ET"
        objects += [
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 2000 800] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>",
            f"<< /Length {len(drawing)} >>\nstream\n{drawing}\nendstream",
        ]
    output = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    start = len(output)
    table = "".join(f"{p:010d} 00000 n \n" for p in offsets)
    total = len(objects) + 1
    output += (
        f"xref\n0 {total}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {total} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF"
    ).encode("latin-1")
    return output


def make_zip(files: dict[str, bytes]) -> bytes:
    memory = BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return memory.getvalue()


def make_docx() -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    package = "http://schemas.openxmlformats.org/package/2006"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    doc_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    cell = "<w:tc><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:tc>"
    return make_zip(
        {
            "[Content_Types].xml": (
                f'<Types xmlns="{package}/content-types">'
                '<Default Extension="rels" ContentType='
                '"application/vnd.openxmlformats-package.relationships+xml"/>'
                f'<Override PartName="/word/document.xml" ContentType="{doc_type}.main+xml"/>'
                "</Types>"
            ).encode(),
            "_rels/.rels": (
                f'<Relationships xmlns="{package}/relationships"><Relationship Id="r1" '
                f'Type="{office}/officeDocument" Target="word/document.xml"/>'
                "</Relationships>"
            ).encode(),
            "word/document.xml": (
                f'<w:document xmlns:w="{w}"><w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
                "<w:r><w:t>Introducción</w:t></w:r></w:p>"
                f"<w:tbl><w:tr>{cell.format('Key')}{cell.format('Value')}</w:tr>"
                "</w:tbl></w:body></w:document>"
            ).encode(),
        }
    )


def make_pptx() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Cell structure"
    table = slide.shapes.add_table(1, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Key", "Value"
    group = slide.shapes.add_group_shape()
    box = group.shapes.add_textbox(Inches(1), Inches(4), Inches(2), Inches(1))
    box.text_frame.text = "Inside a group"
    slide.notes_slide.notes_text_frame.text = "This is in the exam"
    presentation.slides.add_slide(presentation.slide_layouts[6])
    memory = BytesIO()
    presentation.save(memory)
    return memory.getvalue()


LONG = "Photosynthesis turns light into chemical energy in plants " * 3


# --- Extractors ---


def test_pdf_with_page_headings() -> None:
    result = text_extraction.extract_pdf(make_pdf(f"One {LONG}", f"Two {LONG}"))
    assert "## Page 1\n\nOne Photosynthesis" in result
    assert "## Page 2\n\nTwo Photosynthesis" in result
    assert text_extraction.LOW_TEXT_WARNING not in result


def test_pdf_with_almost_no_text_carries_a_warning() -> None:
    result = text_extraction.extract_pdf(make_pdf("Hello"))
    assert result.startswith(text_extraction.LOW_TEXT_WARNING) and "Hello" in result


def test_joins_words_split_by_a_hyphen() -> None:
    raw = "The informa\x02tion\r\nsear￾ching model x\x026\x00"
    assert text_extraction.clean_pdf_text(raw) == "The information\nsearching model x-6"


def test_docx_with_heading_and_table() -> None:
    result = text_extraction.extract_docx(make_docx())
    assert "# Introducción" in result
    assert "| Key | Value |" in result


def test_odt_with_headings_and_paragraphs() -> None:
    ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    xml = f'<d xmlns:t="{ns}"><t:h>Título</t:h><t:p>Un <t:span>año</t:span></t:p></d>'
    data = make_zip({"content.xml": xml.encode()})
    assert text_extraction.extract_odt(data) == "## Título\n\nUn año"


def test_pptx_with_table_group_and_notes() -> None:
    result = text_extraction.extract_pptx(make_pptx())
    for expected in (
        "## Slide 1\n\nCell structure",
        "Key | Value",
        "Inside a group",
        "**Notes:** This is in the exam",
        "## Slide 2",
    ):
        assert expected in result


def test_pptx_with_a_damaged_audio_keeps_its_text() -> None:
    """python-pptx reads the whole file: one bad audio and no slide could be read."""
    with zipfile.ZipFile(BytesIO(make_pptx())) as source:
        files = {name: source.read(name) for name in source.namelist()}
    files["ppt/media/media1.m4a"] = b"SOUND" * 50
    memory = BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_STORED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    data = memory.getvalue().replace(b"SOUND", b"NOISE", 1)  # its checksum no longer matches
    with pytest.raises(zipfile.BadZipFile):
        Presentation(BytesIO(data))
    result = text_extraction.extract_pptx(data)
    assert "Cell structure" in result and "This is in the exam" in result


def test_document_that_inflates_too_much(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(text_extraction, "MAX_DOCUMENT_SIZE", 10)
    for extractor, data in (
        (text_extraction.extract_docx, make_docx()),
        (text_extraction.extract_pptx, make_pptx()),
    ):
        with pytest.raises(ValueError):
            extractor(data)


def test_html_without_embedded_images() -> None:
    html = '<h2>Título</h2><p>Año</p><img src="data:image/png;base64,AAAA" alt="x">'
    result = text_extraction.extract_html(html.encode())
    assert "## Título" in result and "Año" in result
    assert "base64" not in result


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_accents_in_any_encoding(encoding: str) -> None:
    assert text_extraction.extract_plain_text("Programación".encode(encoding)) == (
        "Programación"
    )


def test_the_code_fence_cannot_be_closed_from_inside() -> None:
    result = text_extraction.extract_code(b"a\n```\nb", "java")
    assert result == "````java\na\n```\nb\n````"


# --- ZIP ---


def test_zip_reads_code_and_documents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = text_extraction.extract_zip(
        make_zip(
            {
                "src/Main.java": b"class Main {}",
                "web/index.html": b"<h1>Hello</h1>",
                "unit.pdf": make_pdf(LONG),
                "inner.zip": make_zip({"hidden.txt": b"SECRET"}),
                "../../outside.txt": b"text",
                "broken.docx": b"not a docx",
            }
        )
    )
    assert "## File: src/Main.java\n\n```java\nclass Main {}\n```" in result
    assert "```html\n<h1>Hello</h1>\n```" in result
    assert "## File: unit.pdf\n\n### Page 1\n\nPhotosynthesis" in result
    assert "## File: inner.zip\n\n(This format is not read.)" in result
    assert "SECRET" not in result
    assert "## File: broken.docx\n\n(Could not be read: BadZipFile.)" in result
    assert list(tmp_path.rglob("*")) == []


def test_zip_respects_the_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    data = make_zip({"a.txt": b"AAAA", "b.txt": b"B" * 50, "c.txt": b"CCCC"})
    monkeypatch.setattr(text_extraction, "MAX_FILE_SIZE_IN_ZIP", 10)
    result = text_extraction.extract_zip(data)
    assert "AAAA" in result and "CCCC" in result and "BBB" not in result
    monkeypatch.setattr(text_extraction, "MAX_TOTAL_ZIP_SIZE", 6)
    assert "CCCC" not in text_extraction.extract_zip(data)
    monkeypatch.setattr(text_extraction, "MAX_FILES_IN_ZIP", 1)
    assert "(2 files left unread.)" in text_extraction.extract_zip(data)


def test_an_encrypted_zip_is_not_opened() -> None:
    data = bytearray(make_zip({"a.txt": b"AAAA"}))
    # Bit 0 of the flags, in the local header and in the central directory.
    data[6] |= 1
    data[data.index(b"PK\x01\x02") + 8] |= 1
    assert "it is encrypted" in text_extraction.extract_zip(bytes(data))


# --- The text folder ---

MATERIAL = Material(
    "7:/a.txt", 1, 7, "Unit 1", "Notes", "resource", "/", "a.txt", "u", 1, 1
)
ASSIGNMENT = Assignment(
    3, 1, 8, "Essay", "<pre>a\r\nb</pre><p>Do <b>this</b></p>", 0, 500, 0
)


@pytest.fixture
def connection() -> sqlite3.Connection:
    connection = local_database.connect(":memory:")
    local_database.save_courses(connection, {1: "Biology"})
    return connection


def save(
    connection: sqlite3.Connection,
    files: Path,
    contents: dict[str, bytes],
    assignments: list[Assignment],
    extra: list[Material] | None = None,
) -> None:
    materials = [replace(MATERIAL, id=f"7:/{name}", filename=name) for name in contents]
    local_database.save_course_snapshot(
        connection, 1, materials + (extra or []), assignments, [], [], 0
    )
    for material in materials:
        path = f"Biology/Materials/Notes/{material.filename}"
        (files / path).parent.mkdir(parents=True, exist_ok=True)
        (files / path).write_bytes(contents[material.filename])
        local_database.save_local_path(connection, material.id, path)


def test_generates_once_and_redoes_only_what_changed(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    files, text = tmp_path / "files", tmp_path / "text"
    label = Material("9", 1, 9, "Unit 1", "Notice", "label", text="<i>Careful</i>")
    save(connection, files, {"a.txt": b"one", "x.dwg": b"?"}, [ASSIGNMENT], [label])

    first = text_extraction.update(connection, files, text)
    assert (first.done, first.errors) == (4, [])
    assert first.unsupported == ["x.dwg"]
    drawing = (text / "Biology/Materials/Notes/x.dwg.md").read_text(encoding="utf-8")
    assert "OPEN THE ORIGINAL" in drawing and "Biology/Materials/Notes/x.dwg" in drawing
    md = text / "Biology/Materials/Notes/a.txt.md"
    content = md.read_text(encoding="utf-8")
    assert content.startswith(f"{text_extraction.MARKER}\n# Notes\n")
    # Relative to the project (tmp_path in the tests), so Claude can open it.
    assert "- Original: files/Biology/Materials/Notes/a.txt\n" in content
    assert content.endswith("\none\n")
    description = text / "Biology/Assignments/Essay/description.md"
    assert "Do **this**" in description.read_text(encoding="utf-8")
    assert (text / "Biology/Materials/Notice/text.md").exists()

    assert text_extraction.update(connection, files, text).done == 0
    assert text_extraction.update(connection, files, text, everything=True).done == 4

    source = files / "Biology/Materials/Notes/a.txt"
    source.write_bytes(b"two")
    later = md.stat().st_mtime + 10
    os.utime(source, (later, later))
    assert text_extraction.update(connection, files, text).done == 1
    assert md.read_text(encoding="utf-8").endswith("\ntwo\n")


def test_a_link_can_be_found_and_says_it_was_not_downloaded(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    url = "https://drive.google.com/open?id=1&usp=sharing"
    link = Material("8:/x", 1, 8, "Unit 1", "Slides", "url", filename="x", url=url)
    save(connection, tmp_path / "files", {}, [], [link])
    text_extraction.update(connection, tmp_path / "files", tmp_path / "text")
    md = (tmp_path / "text/Biology/Materials/Slides/text.md").read_text(encoding="utf-8")
    assert "# Slides" in md and url in md
    assert "not downloaded" in md


def test_deletes_leftovers_but_not_the_users_own_notes(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    files, text = tmp_path / "files", tmp_path / "text"
    save(connection, files, {"a.txt": b"one"}, [ASSIGNMENT])
    text_extraction.update(connection, files, text)
    note = text / "Biology/Materials/Notes/my notes.md"
    note.write_text("# Mine", encoding="utf-8")

    local_database.save_course_snapshot(connection, 1, [], [], [], [], 0)
    assert text_extraction.update(connection, files, text).deleted == 2
    assert [p for p in text.rglob("*") if p.is_file()] == [note]
    assert not (text / "Biology/Assignments").exists()
    assert (files / "Biology/Materials/Notes/a.txt").exists()


def test_a_corrupt_file_does_not_stop_the_rest(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    files, text = tmp_path / "files", tmp_path / "text"
    save(connection, files, {"a.pdf": b"rubbish", "b.txt": b"fine", "c.txt": b""}, [])
    summary = text_extraction.update(connection, files, text)
    assert summary.done == 2
    assert len(summary.errors) == 1 and summary.errors[0].startswith("a.pdf")
    assert summary.low_text == ["c.txt"]
    empty = text / "Biology/Materials/Notes/c.txt.md"
    assert "OPEN THE ORIGINAL" in empty.read_text(encoding="utf-8")
    assert list(text.rglob("*.part")) == []


def test_a_text_that_cannot_be_saved_does_not_stop_the_rest_but_a_full_disk_does(
    connection: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files, text = tmp_path / "files", tmp_path / "text"
    save(connection, files, {"a.txt": b"one", "b.txt": b"two"}, [])
    original = Path.write_bytes
    error = OSError(errno.ENOENT, "path too long")

    def fail(path: Path, data: bytes) -> int:
        if path.name.startswith("a.txt"):
            original(path, data[:3])
            raise error
        return original(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail)
    summary = text_extraction.update(connection, files, text)
    assert summary.done == 1
    assert len(summary.errors) == 1 and "path too long" in summary.errors[0]
    assert list(text.rglob("*.part")) == []

    error = OSError(errno.ENOSPC, "No space left on device")
    with pytest.raises(OSError, match="No space left"):
        text_extraction.update(connection, files, text)


def test_what_claude_reviewed_is_kept_until_the_original_changes(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    files, text = tmp_path / "files", tmp_path / "text"
    save(connection, files, {"x.png": b"1"}, [])
    text_extraction.update(connection, files, text)
    md = text / "Biology/Materials/Notes/x.png.md"
    md.write_text(f"{text_extraction.REVIEWED_MARKER}\n# Diagram", encoding="utf-8")

    summary = text_extraction.update(connection, files, text, everything=True)
    assert (summary.done, summary.unsupported) == (0, [])
    assert "Diagram" in md.read_text(encoding="utf-8")

    later = md.stat().st_mtime + 10
    os.utime(files / "Biology/Materials/Notes/x.png", (later, later))
    summary = text_extraction.update(connection, files, text)
    assert (summary.done, summary.unsupported) == (1, ["x.png"])


def test_two_assignments_with_the_same_name_do_not_overwrite_each_other(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    other = replace(ASSIGNMENT, id=4, cmid=12, description="<p>Something else</p>")
    save(connection, tmp_path / "files", {}, [ASSIGNMENT, other])
    text = tmp_path / "text"
    assert text_extraction.update(connection, tmp_path / "files", text).done == 2
    assert "Something else" in (
        text / "Biology/Assignments/Essay (12)/description.md"
    ).read_text(encoding="utf-8")
