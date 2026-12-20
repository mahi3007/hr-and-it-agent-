"""Citation mapping: model outputs [S1] markers only; app resolves exact metadata."""

from __future__ import annotations

from app.ports import RetrievedChunk


def build_source_map(chunks: list[RetrievedChunk]) -> tuple[dict[str, dict], str]:
    """Return ({'S1': {doc, version, page, section, ...}}, formatted_untrusted_context)."""
    source_map: dict[str, dict] = {}
    blocks: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        sid = f"S{idx}"
        page_label = (
            f"{ch.page_start}"
            if ch.page_start == ch.page_end
            else f"{ch.page_start}-{ch.page_end}"
        )
        source_map[sid] = {
            "marker": sid,
            "doc_id": ch.doc_id,
            "doc": ch.title,
            "category": ch.category,
            "version": ch.version,
            "effective_date": ch.effective_date,
            "page": page_label,
            "section": ch.section,
            "score": round(ch.score, 4),
        }
        blocks.append(f"[{sid}] {ch.title} p.{page_label}:\n{ch.text[:900]}")
    context_text = "\n\n---\n\n".join(blocks)
    return source_map, context_text


def resolve_citations(
    source_map: dict[str, dict],
    used_markers: list[str],
    *,
    fallback_top_n: int = 3,
) -> list[dict]:
    """Resolve validated markers to citation objects; strip anything not in source_map."""
    resolved: list[dict] = []
    seen: set[str] = set()
    for marker in used_markers:
        if marker in source_map and marker not in seen:
            resolved.append(source_map[marker])
            seen.add(marker)
    # Do not fabricate markers; if model forgot markers but grounded chunks exist, return top retrieved refs
    if not resolved and source_map and fallback_top_n > 0:
        for sid in sorted(source_map.keys(), key=lambda s: int(s[1:]))[:fallback_top_n]:
            resolved.append(source_map[sid])
    return resolved
