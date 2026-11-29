"""The EL control must act before decoder allocation, with reproducible cached builds."""
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

RECIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECIPE))
from video_enhancement_layer import (apply_video_enhancement_layer, HEADER, OPTION, DEFAULT, PAIR, PAIR_LEGACY_PATCH, PAIR_PATCH)


class VideoEnhancementLayerPatchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = {
            'options/options.h': 'typedef struct MPOpts {\n' + HEADER + '} MPOpts;\n',
            'options/options.c': 'const struct m_option mp_opts[] = {\n' + OPTION + '};\n' + DEFAULT + '};\n',
            'player/loadfile.c': PAIR,
        }
        self.write(self.files)

    def write(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')

    def snapshot(self):
        return {name: (self.root / name).read_bytes() for name in self.files}

    def test_option_is_enabled_by_default_and_patch_is_idempotent(self):
        self.assertTrue(apply_video_enhancement_layer(self.root))
        first = self.snapshot()
        self.assertIn(b'bool video_enhancement_layer;', first['options/options.h'])
        self.assertIn(b'{"video-enhancement-layer", OPT_BOOL(video_enhancement_layer)}', first['options/options.c'])
        self.assertIn(b'.video_enhancement_layer = true,', first['options/options.c'])
        self.assertFalse(apply_video_enhancement_layer(self.root))
        self.assertEqual(first, self.snapshot())

    def test_disabling_deselects_only_el_before_vo_and_removes_pair(self):
        apply_video_enhancement_layer(self.root)
        text = (self.root / 'player/loadfile.c').read_text()
        self.assertIn('demux_stream_is_selected(el)', text)
        self.assertIn('demuxer_select_track(track->demuxer, el, MP_NOPTS_VALUE, false);', text)
        self.assertLess(text.index('demuxer_select_track(' , text.index('if (!mpctx->opts')),
                        text.index('if (!mpctx->vo_chain'))
        self.assertEqual(1, text.count('mp_output_chain_set_el_stream('))
        self.assertIn('mpctx->opts->video_enhancement_layer ? el : NULL', text)
        self.assertNotIn('demuxer_select_track(track->demuxer, track->stream', text)
        self.assertNotIn('dv_profile', text)

    def test_exact_decoder_only_revision_upgrades_cache_without_touching_options(self):
        apply_video_enhancement_layer(self.root)
        path = self.root / 'player/loadfile.c'
        path.write_text(path.read_text().replace(PAIR_PATCH, PAIR_LEGACY_PATCH))
        options = (self.root / 'options/options.c').read_bytes()
        self.assertTrue(apply_video_enhancement_layer(self.root))
        self.assertEqual(options, (self.root / 'options/options.c').read_bytes())
        self.assertIn(PAIR_PATCH, path.read_text())
        self.assertFalse(apply_video_enhancement_layer(self.root))

    def test_partial_patch_is_rejected_without_writing_other_sources(self):
        apply_video_enhancement_layer(self.root)
        (self.root / 'options/options.c').write_text(self.files['options/options.c'])
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            apply_video_enhancement_layer(self.root)
        self.assertEqual(before, self.snapshot())

    def test_unknown_upstream_layout_is_rejected_atomically(self):
        (self.root / 'player/loadfile.c').write_text(PAIR.replace('sh_stream_dependent_sibling', 'changed_upstream_sibling'))
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            apply_video_enhancement_layer(self.root)
        self.assertEqual(before, self.snapshot())

    def test_duplicate_applied_control_is_rejected(self):
        apply_video_enhancement_layer(self.root)
        path = self.root / 'options/options.h'
        path.write_text(path.read_text() + '    bool video_enhancement_layer;\n')
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            apply_video_enhancement_layer(self.root)
        self.assertEqual(before, self.snapshot())

    def test_actual_pinned_sources_accept_the_same_patch(self):
        archive = RECIPE.parents[1] / 'artifacts/mpv-source-downloads/mpv-0.42.0.tar'
        if not archive.is_file():
            self.skipTest('Pinned source archive is not available')
        with tarfile.open(archive) as source:
            names = source.getnames()
            self.write({path: source.extractfile(next(name for name in names if name.endswith('/' + path))).read().decode()
                        for path in self.files})
        self.assertTrue(apply_video_enhancement_layer(self.root))
        self.assertFalse(apply_video_enhancement_layer(self.root))

    def test_build_stamp_tracks_all_three_changed_native_sources(self):
        script = (RECIPE / 'build_native.py').read_text()
        stamps = script[script.index('texture_inputs ='):script.index('texture_source_stamp =')]
        for name in ('options/options.c', 'options/options.h', 'player/loadfile.c'):
            self.assertIn(repr(name), stamps)
        self.assertIn("apply_video_enhancement_layer(source_root / 'mpv')", script)


if __name__ == '__main__':
    unittest.main()
