"""Expose dependent-layer metadata on the base track without showing/selecting EL."""
from pathlib import Path

ANCHOR = '        {"dependent",   SUB_PROP_BOOL(track->dependent_track)},\n'
PATCHED = ANCHOR + (
    '        /* Aurora metadata only: preserve hidden-dependent selection policy. */\n'
    '        {"has-dependent-layer", SUB_PROP_BOOL(track->type == STREAM_VIDEO &&\n'
    '                         sh_stream_dependent_sibling(sh) != NULL),\n'
    '                         .unavailable = track->type != STREAM_VIDEO},\n')


def apply_layered_video_metadata(mpv_source: Path) -> bool:
    path = Path(mpv_source) / 'player/command.c'
    source = path.read_text(encoding='utf-8')
    # The helper's sh_stream argument must be the actual stream, not the copied
    # mp_codec_params p (which can omit DV metadata for MPEG-TS base layers).
    start = source.find('static int get_track_entry(')
    end = source.find('    int ret = 0;', start)
    if start < 0 or end < 0 or 'struct sh_stream *sh = track->stream;' not in source[start:end]:
        raise RuntimeError('Unexpected track-entry metadata source')
    if source.count(PATCHED) == 1 and source.count('"has-dependent-layer"') == 1:
        return False
    if '"has-dependent-layer"' in source or source.count(ANCHOR) != 1:
        raise RuntimeError('Partial or altered dependent-layer metadata patch')
    if ANCHOR not in source[start:end]:
        raise RuntimeError('Dependent-layer anchor is outside track entry')
    path.write_text(source.replace(ANCHOR, PATCHED, 1), encoding='utf-8')
    return True
