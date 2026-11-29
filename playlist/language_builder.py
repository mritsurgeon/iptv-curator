"""English-language sports M3U playlist builder with per-sport other-language fallback."""

import os
from typing import Any, Dict, List, Set

from classification.competition_mapper import CompetitionMapper
from playlist.master_builder import DEFAULT_EPG_URL, write_m3u

ENGLISH_LANGUAGES = ("English", "English + Other")


def _language_rank(ch: Dict[str, Any]) -> int:
    lang = ch.get("language", {}).get("primary", "Unknown")
    if lang == "English":
        return 0
    if lang == "English + Other":
        return 1
    if lang == "Unknown":
        return 2
    return 3


def _channel_sports(ch: Dict[str, Any]) -> Set[str]:
    return {
        s.get("sport", "")
        for s in ch.get("sports", [])
        if isinstance(s, dict) and s.get("sport")
    }


def build_english_playlist(
    channels: List[Dict[str, Any]],
    base_dir: str = ".",
    epg_url: str = DEFAULT_EPG_URL,
    sports_catalogue_path: str = "config/sports_catalogue.json",
    fallback_other_language: bool = True,
) -> int:
    """
    Generate english_sports.m3u containing English and English + Other sports channels.
    When `fallback_other_language=True` (default), any sport that has zero English
    channels automatically falls back to verified other-language channels of that
    same sport, ordered after English channels and clearly labeled as fallback.
    """
    mapper = CompetitionMapper(sports_catalogue_path)
    english_channels = [
        ch for ch in channels
        if ch.get("language", {}).get("primary") in ENGLISH_LANGUAGES
    ]
    english_channels.sort(
        key=lambda ch: (
            _language_rank(ch),
            -float(ch.get("verification", {}).get("score", 0.0)),
        )
    )

    fallback_ids: Set[str] = set()
    selected = list(english_channels)

    if fallback_other_language:
        english_sports: Set[str] = set()
        for ch in english_channels:
            english_sports.update(_channel_sports(ch))

        non_english = [
            ch for ch in channels
            if ch.get("language", {}).get("primary") not in ENGLISH_LANGUAGES
        ]
        non_english.sort(
            key=lambda ch: (
                _language_rank(ch),
                -float(ch.get("verification", {}).get("score", 0.0)),
            )
        )
        for ch in non_english:
            ch_sports = _channel_sports(ch)
            # Only include as fallback if this channel covers a sport missing in English
            if ch_sports and any(s not in english_sports for s in ch_sports):
                selected.append(ch)
                fallback_ids.add(ch["channel_id"])

    def resolve_group(ch: Dict[str, Any]) -> str:
        sports = ch.get("sports", [])
        if not sports:
            base = "English Sports"
        else:
            top = sorted(sports, key=lambda s: s.get("confidence", 0.0), reverse=True)[0]
            base = mapper.get_playlist_group(top.get("sport", ""), top.get("competitions", []))
        if ch["channel_id"] in fallback_ids:
            lang = ch.get("language", {}).get("primary", "Other Language")
            return f"{base} (Fallback - {lang})"
        return base

    out_path = os.path.join(base_dir, "english_sports.m3u")
    return write_m3u(
        out_path,
        selected,
        resolve_group,
        playlist_title="English Sports Channels (with Same-Sport Language Fallback)",
        epg_url=epg_url,
    )
