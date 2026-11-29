"""Sport-specific M3U playlist builder deriving from channel_catalogue.json."""

import os
from typing import Any, Dict, List

from classification.competition_mapper import CompetitionMapper
from classification.sports_classifier import MULTI_SPORT_FLAGSHIP_RE
from playlist.master_builder import DEFAULT_EPG_URL, write_m3u

SPORT_OUTPUT_MAP = {
    "Football": ("football.m3u", "verified_football.m3u8", "Football"),
    "Rugby": ("rugby.m3u", "verified_rugby.m3u8", "Rugby"),
    "Cricket": ("cricket.m3u", "verified_cricket.m3u8", "Cricket"),
    "Tennis": ("tennis.m3u", None, "Tennis"),
    "Combat Sports": ("combat_sports.m3u", "verified_combat.m3u8", "Combat Sports"),
    "Motorsport": ("verified_motorsport.m3u8", None, "Motorsport"),
}


def build_sport_playlists(
    channels: List[Dict[str, Any]],
    base_dir: str = ".",
    epg_url: str = DEFAULT_EPG_URL,
    sports_catalogue_path: str = "config/sports_catalogue.json",
) -> Dict[str, int]:
    """
    Build sport-specific playlists. Multi-sport channels appear in each relevant
    sport playlist without duplicating entries within a single playlist.
    """
    mapper = CompetitionMapper(sports_catalogue_path)
    counts: Dict[str, int] = {}

    for sport_name, (primary_file, legacy_file, title) in SPORT_OUTPUT_MAP.items():
        matching = [
            ch for ch in channels
            if any(s.get("sport") == sport_name for s in ch.get("sports", []))
        ]
        # Prefer English first; keep other-language streams of the same sport right below as fallbacks
        matching.sort(
            key=lambda ch: (
                0 if ch.get("language", {}).get("primary") == "English"
                else (1 if ch.get("language", {}).get("primary") == "English + Other"
                      else (2 if ch.get("language", {}).get("primary") == "Unknown" else 3)),
                -float(ch.get("verification", {}).get("score", 0.0)),
            )
        )

        def resolve_grp(ch: Dict[str, Any], sname: str = sport_name) -> str:
            for s in ch.get("sports", []):
                if s.get("sport") == sname:
                    return mapper.get_playlist_group(sname, s.get("competitions", []))
            return sname

        out_path = os.path.join(base_dir, primary_file)
        cnt = write_m3u(
            out_path,
            matching,
            resolve_grp,
            playlist_title=title,
            epg_url=epg_url,
        )
        counts[primary_file] = cnt

        if legacy_file and legacy_file != primary_file:
            leg_path = os.path.join(base_dir, legacy_file)
            write_m3u(
                leg_path,
                matching,
                resolve_grp,
                playlist_title=title,
                epg_url=epg_url,
            )

    # Dedicated Multi-Sport Networks playlist (channels carrying 2+ sports or flagship networks)
    multi_sport_channels = [
        ch for ch in channels
        if len({s.get("sport") for s in ch.get("sports", []) if s.get("sport") and s.get("sport") != "Multi-Sport"}) >= 2
        or any(s.get("sport") == "Multi-Sport" for s in ch.get("sports", []))
        or bool(MULTI_SPORT_FLAGSHIP_RE.search(ch.get("name", "")))
    ]
    counts["multi_sport.m3u"] = write_m3u(
        os.path.join(base_dir, "multi_sport.m3u"),
        multi_sport_channels,
        lambda ch: "Multi-Sport",
        playlist_title="Multi-Sport Networks",
        epg_url=epg_url,
    )

    return counts

