"""Add an opt-out of mpv's automatic enhancement-layer decoder, before creation.

Default behavior stays enabled. Passing video-enhancement-layer=no sends NULL
to the existing EL owner, so an installed pair is removed rather than retained.
"""
from pathlib import Path


HEADER = '    bool show_dependent_tracks;\n'
HEADER_PATCH = HEADER + '    bool video_enhancement_layer;\n'
OPTION = '    {"show-dependent-tracks", OPT_BOOL(show_dependent_tracks)},\n'
OPTION_PATCH = OPTION + '    {"video-enhancement-layer", OPT_BOOL(video_enhancement_layer)},\n'
DEFAULT = 'static const struct MPOpts mp_default_opts = {\n'
DEFAULT_PATCH = DEFAULT + '    .video_enhancement_layer = true,\n'
PAIR = '''void update_vo_chain_el_pair(struct MPContext *mpctx)
{
    if (!mpctx->vo_chain || !mpctx->vo_chain->filter)
        return;
    struct track *track = mpctx->current_track[0][STREAM_VIDEO];
    mp_output_chain_set_el_stream(mpctx->vo_chain->filter,
        track ? sh_stream_dependent_sibling(track->stream) : NULL);
}
'''
PAIR_LEGACY_PATCH = PAIR.replace(
    '    struct track *track = mpctx->current_track[0][STREAM_VIDEO];\n',
    '    /* Aurora EL decoder control: disable before allocating another decoder. */\n'
    '    struct track *track = mpctx->opts->video_enhancement_layer\n'
    '        ? mpctx->current_track[0][STREAM_VIDEO] : NULL;\n')
PAIR_PATCH = """void update_vo_chain_el_pair(struct MPContext *mpctx)
{
    struct track *track = mpctx->current_track[0][STREAM_VIDEO];
    struct sh_stream *el = track
        ? sh_stream_dependent_sibling(track->stream) : NULL;
    /* Aurora EL decoder control: also stop the unconsumed dependent queue.
     * Selecting BL implicitly selects EL in demuxer_select_track(). Removing
     * only the EL decoder leaves its packets selected and can fill the cache.
     * A dependent track does not propagate deselection back to its BL. Do this
     * even before a vo_chain exists, and repeat after asynchronous track updates.
     */
    if (!mpctx->opts->video_enhancement_layer && el &&
        demux_stream_is_selected(el))
        demuxer_select_track(track->demuxer, el, MP_NOPTS_VALUE, false);
    if (!mpctx->vo_chain || !mpctx->vo_chain->filter)
        return;
    mp_output_chain_set_el_stream(mpctx->vo_chain->filter,
        mpctx->opts->video_enhancement_layer ? el : NULL);
}
"""


def apply_video_enhancement_layer(mpv_source: Path) -> bool:
    edits = (
        ('options/options.h', HEADER, HEADER_PATCH),
        ('options/options.c', OPTION, OPTION_PATCH),
        ('options/options.c', DEFAULT, DEFAULT_PATCH),
        ('player/loadfile.c', PAIR, PAIR_PATCH),
    )
    originals = {name: (Path(mpv_source) / name).read_text(encoding='utf-8') for name, _, _ in edits}
    applied = [originals[name].count(after) == 1 for name, _, after in edits]
    if all(applied):
        if (originals['options/options.h'].count('bool video_enhancement_layer;') != 1 or
                originals['options/options.c'].count('"video-enhancement-layer"') != 1 or
                originals['player/loadfile.c'].count('Aurora EL decoder control:') != 1):
            raise RuntimeError('Duplicate video enhancement-layer control')
        return False
    # Cached sources can already contain the complete first revision. Upgrade
    # only that exact revision; partial/altered patches still fail before writes.
    legacy = (all(applied[:3]) and
              originals['player/loadfile.c'].count(PAIR_LEGACY_PATCH) == 1 and
              originals['options/options.h'].count('bool video_enhancement_layer;') == 1 and
              originals['options/options.c'].count('"video-enhancement-layer"') == 1 and
              originals['player/loadfile.c'].count('Aurora EL decoder control:') == 1)
    if legacy:
        (Path(mpv_source) / 'player/loadfile.c').write_text(
            originals['player/loadfile.c'].replace(PAIR_LEGACY_PATCH, PAIR_PATCH, 1),
            encoding='utf-8')
        return True
    if any(applied) or any('video_enhancement_layer' in text or 'video-enhancement-layer' in text
                           for text in originals.values()):
        raise RuntimeError('Partial or altered video enhancement-layer control')
    patched = dict(originals)
    for name, before, after in edits:
        if originals[name].count(before) != 1:
            raise RuntimeError('Unexpected enhancement-layer control source: ' + name)
        patched[name] = patched[name].replace(before, after, 1)
    for name, text in patched.items():
        (Path(mpv_source) / name).write_text(text, encoding='utf-8')
    return True
