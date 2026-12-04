"""Markdown/text chunking with source and access-control metadata."""

import re
from typing import Any


def chunk_markdown(
    content: str,
    *,
    doc_id: str,
    source_file: str,
    access_scope: str = "public",
    chunk_size: int = 550,
    overlap: int = 80,
) -> list[dict[str, Any]]:
    """Split markdown by headings and character budget while preserving metadata."""
    lines = content.splitlines()
    sections: list[tuple[str, str]] = []
    current_title = "Overview"
    current_buf: list[str] = []

    for line in lines:
        heading_match = re.match(r"^#{1,3}\s+(.+)$", line.strip())
        if heading_match:
            if current_buf:
                sections.append((current_title, "\n".join(current_buf).strip()))
                current_buf = []
            current_title = heading_match.group(1).strip()
        else:
            current_buf.append(line)

    if current_buf:
        sections.append((current_title, "\n".join(current_buf).strip()))

    chunks: list[dict[str, Any]] = []
    chunk_idx = 0
    for section_title, body in sections:
        if not body:
            continue
        start = 0
        while start < len(body):
            end = min(len(body), start + chunk_size)
            piece = body[start:end].strip()
            if piece:
                chunk_id = f"{doc_id}::chunk_{chunk_idx}"
                chunks.append(
                    {
                        "chunk_id": chunk_id,
                        "doc_id": doc_id,
                        "source_file": source_file,
                        "section_title": section_title,
                        "access_scope": access_scope,
                        "text": f"[{source_file} - {section_title}]\n{piece}",
                        "raw_text": piece,
                    }
                )
                chunk_idx += 1
            if end >= len(body):
                break
            start = max(start + 1, end - overlap)

    return chunks

