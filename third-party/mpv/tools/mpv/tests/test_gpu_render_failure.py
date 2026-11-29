#!/usr/bin/env python3
"""Verify the pinned-tree patch and execute its actual renderer return/cleanup path with host stubs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

RECIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECIPE))
from gpu_render_failure import apply_gpu_render_failure, MARKER


class GpuRenderFailurePatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        name = os.environ.get("AURORA_MPV_TEST_ARCHIVE")
        if not name:
            raise unittest.SkipTest("Supply the pinned AURORA_MPV_TEST_ARCHIVE")
        archive = Path(name)
        locked = json.loads((RECIPE / "sources.lock.json").read_text(encoding="utf-8"))["sources"]["mpv"]
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == locked["sha256"]
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        with tarfile.open(archive) as bundle:
            bundle.extractall(root, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        cls.pristine = next(p for p in root.iterdir() if p.is_dir())

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "mpv"
        shutil.copytree(self.pristine, self.source)

    def snapshot(self):
        return {p.relative_to(self.source): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.source.rglob("*") if p.is_file()}

    def test_pinned_patch_is_idempotent_and_preserves_blue_debug_clear(self):
        self.assertTrue(apply_gpu_render_failure(self.source))
        before = self.snapshot()
        self.assertFalse(apply_gpu_render_failure(self.source))
        self.assertEqual(before, self.snapshot())
        video = (self.source / "video/out/gpu/video.c").read_text(encoding="utf-8")
        self.assertIn("float color[4] = {0.0, 0.05, 0.5, 1.0};", video)
        self.assertIn("return p->broken_frame;", video)
        exports = (RECIPE / "core_exports.map").read_text(encoding="utf-8")
        self.assertNotIn("gl_video_frame_broken", exports)

    def test_changed_layout_does_not_leave_partially_patched_sources(self):
        backend = self.source / "video/out/gpu/libmpv_gpu.c"
        backend.write_text(backend.read_text(encoding="utf-8").replace("    return 0;\n}", "    return 7;\n}"), encoding="utf-8")
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            apply_gpu_render_failure(self.source)
        self.assertEqual(before, self.snapshot())

    def test_partial_patch_is_rejected_without_writing_more_files(self):
        header = self.source / "video/out/gpu/video.h"
        header.write_text(header.read_text(encoding="utf-8") + "\n// " + MARKER + "\n", encoding="utf-8")
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            apply_gpu_render_failure(self.source)
        self.assertEqual(before, self.snapshot())

    def test_actual_render_function_reports_broken_draw_and_always_runs_done_frame(self):
        compiler = os.environ.get("AURORA_MPV_HOST_CC") or shutil.which("cc") or shutil.which("clang")
        if not compiler:
            self.skipTest("Supply AURORA_MPV_HOST_CC for the host renderer behavior test")
        apply_gpu_render_failure(self.source)
        backend = (self.source / "video/out/gpu/libmpv_gpu.c").read_text(encoding="utf-8")
        start = backend.index("static int render(")
        end = backend.index("\nstatic struct mp_image *get_image", start)
        video = (self.source / "video/out/gpu/video.c").read_text(encoding="utf-8")
        getter_start = video.index("bool gl_video_frame_broken(")
        getter_end = video.index("\nvoid gl_video_reset(", getter_start)
        root = Path(self.temp.name)
        (root / "render_under_test.inc").write_text(video[getter_start:getter_end] + "\n" + backend[start:end], encoding="utf-8")
        executable = root / ("render-test.exe" if os.name == "nt" else "render-test")
        built = subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(root),
            str(RECIPE / "tests/gpu_render_failure_host.c"), "-o", str(executable)], capture_output=True, text=True)
        self.assertEqual(0, built.returncode, built.stdout + built.stderr)
        ran = subprocess.run([str(executable)], capture_output=True, text=True)
        self.assertEqual(0, ran.returncode, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
