"""Metadata must not expose EL tracks or change demux selection."""
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

RECIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECIPE))
from layered_video_metadata import apply_layered_video_metadata, ANCHOR, PATCHED


class LayeredVideoMetadataTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'player/command.c'
        self.path.parent.mkdir()
        self.source = ('static int get_track_entry(int item, int action, void *arg, void *ctx)\n'
                       '{\n    struct sh_stream *sh = track->stream;\n'
                       '    struct m_sub_property props[] = {\n' + ANCHOR +
                       '    };\n    int ret = 0;\n}\n')
        self.path.write_text(self.source)

    def test_idempotent_metadata_only_on_actual_video_stream(self):
        self.assertTrue(apply_layered_video_metadata(self.root))
        first = self.path.read_bytes()
        self.assertFalse(apply_layered_video_metadata(self.root))
        self.assertEqual(first, self.path.read_bytes())
        text = first.decode()
        self.assertIn('sh_stream_dependent_sibling(sh) != NULL', text)
        self.assertIn('.unavailable = track->type != STREAM_VIDEO', text)
        self.assertNotIn('sh_stream_dependent_sibling(p)', text)
        self.assertNotIn('show-dependent-tracks', text)
        self.assertNotIn('demuxer_select_track', text)
        self.assertNotIn('dv_profile', text)

    def test_partial_patch_rejected_without_write(self):
        self.path.write_text(self.source + '"has-dependent-layer"')
        before = self.path.read_bytes()
        with self.assertRaises(RuntimeError):
            apply_layered_video_metadata(self.root)
        self.assertEqual(before, self.path.read_bytes())

    def test_changed_track_stream_type_rejected_without_write(self):
        self.path.write_text(self.source.replace('struct sh_stream *sh', 'struct other *sh'))
        before = self.path.read_bytes()
        with self.assertRaises(RuntimeError):
            apply_layered_video_metadata(self.root)
        self.assertEqual(before, self.path.read_bytes())

    def test_unknown_or_duplicate_anchor_rejected(self):
        for text in (self.source.replace(ANCHOR, ''), self.source + ANCHOR):
            self.path.write_text(text)
            before = self.path.read_bytes()
            with self.assertRaises(RuntimeError):
                apply_layered_video_metadata(self.root)
            self.assertEqual(before, self.path.read_bytes())

    def test_recipe_and_corresponding_sources_include_metadata_patch(self):
        builder = (RECIPE / 'build_native.py').read_text(encoding='utf-8')
        self.assertIn('from layered_video_metadata import apply_layered_video_metadata', builder)
        self.assertIn("apply_layered_video_metadata(source_root / 'mpv')", builder)
        stamps = builder[builder.index('texture_inputs ='):builder.index('texture_source_stamp =')]
        self.assertIn("'player/command.c'", stamps)
        self.assertIn("'layered_video_metadata.py'", (RECIPE / 'package_materials.py').read_text())

    def test_actual_pinned_command_source(self):
        archive = RECIPE.parents[1] / 'artifacts/mpv-source-downloads/mpv-0.42.0.tar'
        if not archive.is_file():
            self.skipTest('Pinned archive not available')
        with tarfile.open(archive) as source:
            member = next(m for m in source.getmembers() if m.name.endswith('/player/command.c'))
            self.path.write_text(source.extractfile(member).read().decode(), encoding="utf-8")
        self.assertTrue(apply_layered_video_metadata(self.root))
        self.assertFalse(apply_layered_video_metadata(self.root))
        self.assertEqual(1, self.path.read_text(encoding="utf-8").count(PATCHED))


if __name__ == '__main__':
    unittest.main()
