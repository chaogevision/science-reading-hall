"""Focused regression checks for local sharing and portable packaging."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import shared_audio


class SharedAudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "original"
        (self.source / "lessons").mkdir(parents=True)
        (self.source / "index.html").write_text("original index")
        self.ready = {"lesson-a": {}, "lesson-b": {}}
        self.add_lesson("lesson-a", {"the": b"ID3" + b"a" * 700, "us": b"ID3" + b"b" * 700})
        self.add_lesson("lesson-b", {"the": b"ID3" + b"a" * 700, "us": b"ID3" + b"c" * 700})
        self.site = self.root / "converted"

    def tearDown(self):
        self.tmp.cleanup()

    def add_lesson(self, slug, clips):
        lesson = self.source / "lessons" / slug
        (lesson / "data").mkdir(parents=True)
        (lesson / "assets/audio/words").mkdir(parents=True)
        (lesson / "index.html").write_text("unchanged page")
        (lesson / "assets/audio/warm_w1.mp3").write_bytes(b"ID3" + b"z" * 700)
        mapping = {}
        for word, content in clips.items():
            ref = f"assets/audio/words/w_{word}.mp3"
            (lesson / ref).write_bytes(content)
            mapping[word] = ref
        (lesson / "data/audio_timings.js").write_text(
            'window.AUDIO_TIMINGS = {"warm_w1":[[0,1]]};\nwindow.WORD_AUDIO_MAP = '
            + json.dumps(mapping) + ';\n')

    def test_shares_identical_bytes_but_preserves_different_recordings(self):
        shared_audio.prepare_site(self.source, self.site, self.ready)
        result = shared_audio.verify_site(self.source, self.site, self.ready)
        self.assertEqual(result["wordMappings"], 4)
        self.assertEqual(result["sharedFiles"], 3)
        self.assertEqual(result["wordsWithMultipleRecordings"], 1)
        maps = [shared_audio.read_map(self.site / "lessons" / s / "data/audio_timings.js")[3] for s in self.ready]
        self.assertEqual(maps[0]["the"], maps[1]["the"])
        self.assertNotEqual(maps[0]["us"], maps[1]["us"])

    def test_missing_or_changed_shared_recording_is_rejected(self):
        shared_audio.prepare_site(self.source, self.site, self.ready)
        lesson = self.site / "lessons/lesson-a"
        mapping = shared_audio.read_map(lesson / "data/audio_timings.js")[3]
        clip = (lesson / mapping["the"]).resolve()
        clip.write_bytes(b"ID3" + b"x" * 700)
        with self.assertRaises(ValueError):
            shared_audio.site_audio_digest(self.site, lesson)
        with self.assertRaises(ValueError):
            shared_audio.verify_site(self.source, self.site, self.ready)

    def test_path_traversal_and_symlink_are_rejected(self):
        lesson = self.source / "lessons/lesson-a"
        with self.assertRaises(ValueError):
            shared_audio.audio_bytes(self.source, lesson, "../../../../etc/passwd.mp3")
        link = lesson / "assets/audio/words/w_link.mp3"
        try:
            link.symlink_to(lesson / "assets/audio/words/w_the.mp3")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            shared_audio.prepare_site(self.source, self.site, self.ready)

    def test_single_lesson_package_includes_only_required_shared_audio(self):
        shared_audio.prepare_site(self.source, self.site, self.ready)
        output = self.root / "single.zip"
        p = subprocess.run([sys.executable, str(ROOT / "tools/package_lesson.py"), "lesson-a",
                            "--site", str(self.site), "--output", str(output)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)
        with ZipFile(output) as z:
            names = z.namelist()
            clips = [x for x in names if x.endswith('.mp3') and '/shared-word-audio/' in x]
            self.assertEqual(len(clips), 2)
            self.assertFalse(any('/lesson-b/' in x for x in names))
            self.assertIsNone(z.testzip())


if __name__ == "__main__":
    unittest.main()
