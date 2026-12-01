"""Pre-conversion report baseline for disposable migration fixtures only.

This preserves the historical preflight comparison, not an independent oracle
for shared production transforms. Their own regression tests check semantics.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.custom_cover_assets import is_uploaded_cover_id
from news_bulletin_playlist.legacy_materialization import (
    pause_dormant_legacy_playlists,
    preview_legacy_materialization,
)
from news_bulletin_playlist.managed_state import ManagedStateStore
from news_bulletin_playlist.portable_playlist_metadata import exception_payload


def legacy_baseline(data_dir: Path) -> dict[str, object]:
    """Capture pre-conversion fixture semantics without consulting the v11 report."""
    path = data_dir / "managed-state.json"
    original = path.read_bytes()
    previous = ManagedStateStore(path, catalog=BUILTIN_CATALOG).load_readonly()
    preview = preview_legacy_materialization(BUILTIN_CATALOG, previous)
    normalized = pause_dormant_legacy_playlists(BUILTIN_CATALOG, previous)

    sources: list[dict[str, object]] = []
    for source in preview.original_runtime.sources:
        show_id = next(
            (
                ref.external_id
                for ref in source.external_references
                if ref.system == "spotify" and ref.resource_type == "show"
            ),
            None,
        )
        sources.append(
            {
                "id": source.id,
                "spotify_show_id": show_id,
                "enabled": source.enabled,
                "parser_id": source.parser_id,
                "collection_filter_id": source.collection_filter_id,
                "temporal_strategy": source.temporal_strategy.value,
                "public_release_mode": source.public_release_mode.value,
                "timezone": source.timezone.key,
            }
        )

    playlists: list[dict[str, object]] = []
    for playlist in normalized.playlists:
        runtime = next(
            (item for item in preview.original_runtime.playlists if item.id == playlist.id),
            None,
        )
        playlists.append(
            {
                "id": playlist.id,
                "template_id": playlist.template_id,
                "name": playlist.display_name,
                "enabled": playlist.enabled,
                "spotify_playlist_id": playlist.destination.external_id,
                "source_ids": list(playlist.source_ids),
                "cover_id": playlist.cover_id,
                "retention_hours": playlist.retention_hours,
                "max_episodes": playlist.max_episodes,
                "min_duration_seconds": playlist.min_duration_seconds,
                "max_duration_seconds": playlist.max_duration_seconds,
                "effective_edition_exceptions": (
                    [exception_payload(item) for item in runtime.duration_policy.exceptions]
                    if runtime is not None
                    else []
                ),
            }
        )

    templates = [
        {
            "id": item.definition.id,
            "source_ids": list(item.definition.default_source_ids),
            "cover_id": item.definition.cover_id,
            "duration_exceptions": [
                exception_payload(exc) for exc in item.definition.duration_policy.exceptions
            ],
        }
        for item in preview.template_snapshots
    ]
    historical_ids = (
        {item.definition.cover_id for item in preview.template_snapshots}
        | {item.cover_id for item in previous.playlists}
        | {item.cover_id for item in previous.templates}
    )
    cover_ids = sorted(cid for cid in historical_ids if not is_uploaded_cover_id(cid))
    return {
        "legacy_state_sha256": hashlib.sha256(original).hexdigest(),
        "destination_count": len(playlists),
        "source_count": len(sources),
        "template_count": len(templates),
        "sources": sources,
        "playlists": playlists,
        "owner_templates": templates,
        "historical_cover_ids": cover_ids,
    }
