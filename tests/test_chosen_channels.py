"""Tests for the chosen channel list workflow, alias matching, and M3U output."""

from datetime import datetime, timezone
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from daily_curator_pipeline import (
    CuratorPipeline,
    load_chosen_channel_entries,
    match_chosen_channel,
)
from database.models import VerificationResultRecord
from discovery.base_provider import CandidateChannel
from playlist.language_builder import build_english_playlist
from playlist.sport_builder import build_sport_playlists
from verification.stream_validator import StreamValidator


class TestChosenChannels(unittest.TestCase):
    def test_default_config_loads_all_17_chosen_channels(self):
        entries = load_chosen_channel_entries()
        self.assertEqual(len(entries), 17)
        names = [e["name"] for e in entries]
        for expected in (
            "SuperSport Grandstand (DStv Ch. 201)",
            "SuperSport Rugby (DStv Ch. 211)",
            "DStv Stream Channel 245",
            "SuperSport YouTube",
            "ITV1 / ITVX",
            "S4C",
            "Virgin Media One / Virgin Media Play",
            "TF1 / TF1+",
            "Stan Sport",
            "Nine",
            "Sky / Sky Sport Now",
            "RugbyPass TV",
            "Premier Sports",
            "Sky Italia",
            "WOWOW",
            "ESPN",
            "RPTV",
        ):
            self.assertIn(expected, names)

    def test_boundary_safe_matching_avoids_false_positives(self):
        entries = load_chosen_channel_entries()
        self.assertEqual(
            match_chosen_channel("SuperSport Rugby HD ZA", entries)["name"],
            "SuperSport Rugby (DStv Ch. 211)",
        )
        self.assertEqual(
            match_chosen_channel("TF1 HD FR", entries)["name"],
            "TF1 / TF1+",
        )
        self.assertEqual(
            match_chosen_channel("S4C HD Wales", entries)["name"],
            "S4C",
        )
        self.assertEqual(
            match_chosen_channel("Channel 9 Sydney", entries)["name"],
            "Nine",
        )
        self.assertEqual(
            match_chosen_channel("WOWOW Live JP", entries)["name"],
            "WOWOW",
        )
        self.assertEqual(
            match_chosen_channel("RPTV Sports", entries)["name"],
            "RPTV",
        )

        # False-positive guards for short names
        self.assertIsNone(match_chosen_channel("Nineteen News Channel", entries))
        self.assertIsNone(match_chosen_channel("Channel 90 Movies", entries))
        self.assertIsNone(match_chosen_channel("Espionage TV", entries))
        self.assertIsNone(match_chosen_channel("Skyline Weather HD", entries))

    def test_run_chosen_channels_builds_verified_m3u_including_fta_channels(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree("config", os.path.join(tmp, "config"))

            def mock_verify(url: str) -> VerificationResultRecord:
                now = datetime.now(timezone.utc).isoformat()
                if "dead" in url:
                    return VerificationResultRecord(
                        url=url,
                        checked_at=now,
                        is_accessible=False,
                        requires_auth=False,
                        has_video=False,
                        has_audio=False,
                        playback_ok=False,
                        stream_format="hls",
                        failure_reason="http_404",
                    )
                return VerificationResultRecord(
                    url=url,
                    checked_at=now,
                    is_accessible=True,
                    requires_auth=False,
                    has_video=True,
                    has_audio=True,
                    playback_ok=True,
                    stream_format="hls",
                    resolution="1080p (50fps)",
                    video_codec="h264",
                    audio_codec="aac",
                    audio_languages=["eng"],
                    latency_ms=180.0,
                    fps=50,
                )

            pipe = CuratorPipeline(base_dir=tmp, validator=StreamValidator(validator_fn=mock_verify))

            fake_candidates = [
                CandidateChannel(
                    name="SuperSport Rugby HD",
                    stream_url="https://mock.test/ss_rugby.m3u8",
                    source_id="iptv_org_sports",
                    source_url="https://mock.test/list.m3u",
                ),
                CandidateChannel(
                    name="TF1 HD",
                    stream_url="https://mock.test/tf1.m3u8",
                    source_id="free_tv_iptv",
                    source_url="https://mock.test/list.m3u",
                ),
                CandidateChannel(
                    name="WOWOW Live",
                    stream_url="https://mock.test/wowow_dead.m3u8",
                    source_id="free_tv_iptv",
                    source_url="https://mock.test/list.m3u",
                ),
                CandidateChannel(
                    name="Random Cooking Channel",
                    stream_url="https://mock.test/cooking.m3u8",
                    source_id="free_tv_iptv",
                    source_url="https://mock.test/list.m3u",
                ),
            ]

            with patch.object(pipe.epg_fetcher, "fetch_and_store", return_value={"channels_index": {}, "stats": {}}), \
                 patch.object(pipe.discovery_mgr, "run_discovery", return_value=(fake_candidates, [], {})):
                res = pipe.run_chosen_channels(
                    channels_csv="SuperSport Rugby (DStv Ch. 211), TF1 / TF1+, WOWOW",
                    output_file="chosen_channels.m3u",
                )

            self.assertEqual(res["written_channels"], 2)
            self.assertEqual(res["matched_by_channel"]["SuperSport Rugby (DStv Ch. 211)"], 1)
            self.assertEqual(res["matched_by_channel"]["TF1 / TF1+"], 1)
            self.assertEqual(res["matched_by_channel"]["WOWOW"], 0)
            self.assertIn("WOWOW", res["missing_channels"])

            m3u_path = os.path.join(tmp, "chosen_channels.m3u")
            self.assertTrue(os.path.exists(m3u_path))
            with open(m3u_path, "r", encoding="utf-8") as f:
                content = f.read()

            self.assertIn("https://mock.test/ss_rugby.m3u8", content)
            self.assertIn("https://mock.test/tf1.m3u8", content)
            # Failed gatekeeper stream and unrequested channel must never leak
            self.assertNotIn("https://mock.test/wowow_dead.m3u8", content)
            self.assertNotIn("https://mock.test/cooking.m3u8", content)
            # Preserves user-chosen ordering (SuperSport Rugby before TF1)
            self.assertLess(
                content.index("https://mock.test/ss_rugby.m3u8"),
                content.index("https://mock.test/tf1.m3u8"),
            )

    def test_english_playlist_falls_back_to_other_language_for_missing_sport(self):
        with tempfile.TemporaryDirectory() as tmp:
            channels = [
                {
                    "channel_id": "ch_eng_fb",
                    "name": "Sky Sports Football",
                    "language": {"primary": "English"},
                    "sports": [{"sport": "Football", "competitions": [], "confidence": 0.9}],
                    "stream": {"url": "https://mock.test/eng_fb.m3u8"},
                    "epg": {},
                    "verification": {"score": 90.0},
                },
                {
                    "channel_id": "ch_es_fb",
                    "name": "Movistar LaLiga",
                    "language": {"primary": "Other Language"},
                    "sports": [{"sport": "Football", "competitions": [], "confidence": 0.9}],
                    "stream": {"url": "https://mock.test/es_fb.m3u8"},
                    "epg": {},
                    "verification": {"score": 80.0},
                },
                {
                    "channel_id": "ch_fr_rugby",
                    "name": "Canal+ Rugby",
                    "language": {"primary": "Other Language"},
                    "sports": [{"sport": "Rugby", "competitions": [], "confidence": 0.9}],
                    "stream": {"url": "https://mock.test/fr_rugby.m3u8"},
                    "epg": {},
                    "verification": {"score": 72.0},
                },
            ]

            count = build_english_playlist(channels, base_dir=tmp)
            self.assertEqual(count, 2)
            with open(os.path.join(tmp, "english_sports.m3u"), "r", encoding="utf-8") as f:
                m3u = f.read()

            # English Football is included; Spanish Football is NOT needed because English Football exists
            self.assertIn("https://mock.test/eng_fb.m3u8", m3u)
            self.assertNotIn("https://mock.test/es_fb.m3u8", m3u)
            # French Rugby IS included as a same-sport fallback because zero English Rugby channels exist
            self.assertIn("https://mock.test/fr_rugby.m3u8", m3u)
            self.assertIn("Fallback - Other Language", m3u)

            # Sport playlist places English ahead of Other Language for Football
            build_sport_playlists(channels, base_dir=tmp)
            with open(os.path.join(tmp, "football.m3u"), "r", encoding="utf-8") as f:
                fb_m3u = f.read()
            self.assertLess(
                fb_m3u.index("https://mock.test/eng_fb.m3u8"),
                fb_m3u.index("https://mock.test/es_fb.m3u8"),
            )

    def test_chosen_channels_falls_back_to_other_language_same_sport(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree("config", os.path.join(tmp, "config"))

            def mock_verify(url: str) -> VerificationResultRecord:
                now = datetime.now(timezone.utc).isoformat()
                return VerificationResultRecord(
                    url=url,
                    checked_at=now,
                    is_accessible=True,
                    requires_auth=False,
                    has_video=True,
                    has_audio=True,
                    playback_ok=True,
                    stream_format="hls",
                    resolution="1080p (50fps)",
                    video_codec="h264",
                    audio_codec="aac",
                    audio_languages=["fra"],
                    latency_ms=190.0,
                    fps=50,
                )

            pipe = CuratorPipeline(base_dir=tmp, validator=StreamValidator(validator_fn=mock_verify))

            # Pre-seed a working French Rugby channel in SQLite (not in chosen list)
            french_rugby = [
                CandidateChannel(
                    name="Canal+ Rugby FR",
                    stream_url="https://mock.test/canal_rugby_fr.m3u8",
                    source_id="iptv_org_sports",
                    source_url="https://mock.test/list.m3u",
                )
            ]
            pipe.process_candidates(french_rugby, epg_channels_index={}, allow_non_sports=False)

            with patch.object(pipe.epg_fetcher, "fetch_and_store", return_value={"channels_index": {}, "stats": {}}), \
                 patch.object(pipe.discovery_mgr, "run_discovery", return_value=([], [], {})):
                res = pipe.run_chosen_channels(
                    channels_csv="SuperSport Rugby (DStv Ch. 211)",
                    output_file="chosen_channels.m3u",
                    fallback_sport="Rugby",
                )

            self.assertEqual(res["fallback_channels_added"], 1)
            self.assertEqual(res["written_channels"], 1)
            with open(os.path.join(tmp, "chosen_channels.m3u"), "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("https://mock.test/canal_rugby_fr.m3u8", content)
            self.assertIn("Fallback - Rugby", content)

    def test_failed_mirror_does_not_wipe_existing_active_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree("config", os.path.join(tmp, "config"))

            def mock_verify(url: str) -> VerificationResultRecord:
                now = datetime.now(timezone.utc).isoformat()
                if "dead_mirror" in url:
                    return VerificationResultRecord(
                        url=url, checked_at=now, is_accessible=False, requires_auth=False,
                        has_video=False, has_audio=False, playback_ok=False,
                        stream_format="hls", failure_reason="http_error_404",
                    )
                return VerificationResultRecord(
                    url=url, checked_at=now, is_accessible=True, requires_auth=False,
                    has_video=True, has_audio=True, playback_ok=True,
                    stream_format="hls", resolution="1080p (50fps)",
                    video_codec="h264", audio_codec="aac", audio_languages=["eng"],
                    latency_ms=150.0, fps=50,
                )

            pipe = CuratorPipeline(base_dir=tmp, validator=StreamValidator(validator_fn=mock_verify))

            # 1. Verify working SuperSport Rugby stream
            pipe.process_candidates(
                [
                    CandidateChannel(
                        name="SuperSport Rugby",
                        stream_url="https://mock.test/ss_rugby_good.m3u8",
                        source_id="github_code_search",
                        source_url="https://mock.test/good.m3u",
                    )
                ],
                epg_channels_index={},
            )
            # 2. Now test a dead mirror with the exact same channel name
            pipe.process_candidates(
                [
                    CandidateChannel(
                        name="SuperSport Rugby",
                        stream_url="https://mock.test/ss_rugby_dead_mirror.m3u8",
                        source_id="github_code_search",
                        source_url="https://mock.test/bad.m3u",
                    )
                ],
                epg_channels_index={},
            )

            active = pipe.db.get_all_channels(status="active")
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["name"], "SuperSport Rugby")
            self.assertGreater(float(active[0]["score"]), 40.0)


if __name__ == "__main__":
    unittest.main()
