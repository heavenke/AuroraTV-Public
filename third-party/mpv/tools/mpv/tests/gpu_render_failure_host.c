/* Executes the patched upstream render() and getter, rather than reimplementing their return logic. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#define MPV_ERROR_GENERIC -20
#define MPV_RENDER_PARAM_DEPTH 1
#define MPV_RENDER_PARAM_FLIP_Y 2
#define RENDER_FRAME_DEF 3
typedef struct { int type; void *data; } mpv_render_param;
struct gl_video { bool broken_frame, next_broken; };
struct format { int component_depth[4]; };
struct ra_tex { struct { struct format *format; } params; };
struct ra_fbo { struct ra_tex *tex; bool flip; };
struct vo_frame { bool display_synced; };
struct libmpv_gpu_context;
struct functions {
    int (*wrap_fbo)(struct libmpv_gpu_context *, mpv_render_param *, struct ra_tex **);
    void (*done_frame)(struct libmpv_gpu_context *, bool);
};
struct libmpv_gpu_context { struct functions *fns; };
struct priv { struct libmpv_gpu_context *context; struct gl_video *renderer; };
struct render_backend { void *priv; };
static int wrap_error, draw_calls, done_calls, observed_depth;
static struct format format = {.component_depth = {8, 8, 8, 8}};
static struct ra_tex target_texture = {.params = {.format = &format}};

static int wrap(struct libmpv_gpu_context *ctx, mpv_render_param *params, struct ra_tex **out)
{
    (void)ctx; (void)params;
    if (wrap_error < 0) return wrap_error;
    *out = &target_texture;
    return 0;
}
static void done(struct libmpv_gpu_context *ctx, bool synced)
{
    (void)ctx; (void)synced;
    done_calls++;
}
static void *get_mpv_render_param(mpv_render_param *params, int type, void *fallback)
{
    for (; params && params->type; params++) if (params->type == type) return params->data;
    return fallback;
}
static void gl_video_set_fb_depth(struct gl_video *video, int depth)
{
    (void)video;
    observed_depth = depth;
}
static void gl_video_render_frame(struct gl_video *video, struct vo_frame *frame, const struct ra_fbo *target, int flags)
{
    (void)frame;
    assert(target->tex == &target_texture);
    assert(flags == RENDER_FRAME_DEF);
    video->broken_frame = video->next_broken;
    draw_calls++;
}

#include "render_under_test.inc"

int main(void)
{
    struct functions functions = {.wrap_fbo = wrap, .done_frame = done};
    struct libmpv_gpu_context context = {.fns = &functions};
    struct gl_video video = {0};
    struct priv private = {.context = &context, .renderer = &video};
    struct render_backend backend = {.priv = &private};
    struct vo_frame frame = {0};
    mpv_render_param params[] = {{0, NULL}};
    assert(render(&backend, params, &frame) == 0);
    assert(draw_calls == 1 && done_calls == 1 && observed_depth == 8);
    video.next_broken = true;
    assert(render(&backend, params, &frame) == MPV_ERROR_GENERIC);
    assert(draw_calls == 2 && done_calls == 2);
    assert(gl_video_frame_broken(&video));
    video.next_broken = false;
    assert(render(&backend, params, &frame) == 0);
    assert(draw_calls == 3 && done_calls == 3 && !gl_video_frame_broken(&video));
    const int failures[] = {-4, -18, -20};
    for (unsigned i = 0; i < sizeof(failures) / sizeof(failures[0]); i++) {
        wrap_error = failures[i];
        assert(render(&backend, params, &frame) == failures[i]);
        assert(draw_calls == 3 && done_calls == 3);
    }
    puts("render failure return, backend cleanup and FBO error propagation passed");
    return 0;
}
