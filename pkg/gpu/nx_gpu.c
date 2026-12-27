// wgpu-native glue for points.wgsl: one offscreen pass chain and a readback. No policy lives here.
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <webgpu/webgpu.h>
#include <webgpu/wgpu.h>

static const char SHADER[] = {
#embed "points.wgsl"
};

typedef struct {
    WGPUBuffer buffer;
    uint64_t size;
} Grown;

typedef struct {
    bool done;
    void *result;
} Request;

// A frame on its way back. Two, so that one can be drawn while the one before it is read.
typedef struct {
    Grown buffer;
    WGPUSubmissionIndex submission;
    uint32_t width, height;
    Request mapped;
    bool pending;
} Readback;

typedef struct {
    WGPUInstance instance;
    WGPUAdapter adapter;
    WGPUDevice device;
    WGPUQueue queue;
    WGPURenderPipeline disc, glow, image, line, tone;
    WGPUBuffer uniform;
    WGPUBindGroup uniform_group;
    Grown points, lines, quads, texels;
    WGPUBindGroupLayout texel_layout;
    WGPUBindGroup texel_group;
    Readback readback[2];
    uint32_t next_readback;
    uint32_t point_count, line_count, quad_count;
    uint32_t width, height;
    WGPUTexture disc_tex, depth_tex, acc_tex, out_tex;
    WGPUTextureView disc_view, depth_view, acc_view, out_view;
    WGPUBindGroup tone_group;
    // Set by the device's error callbacks; every later call fails.
    bool failed;
} Gpu;

enum { UNIFORM_BYTES = 112, POINT_BYTES = 16, LINE_BYTES = 20, QUAD_BYTES = 64, TEXEL_BYTES = 16 };

static WGPUStringView text(const char *s) { return (WGPUStringView){ s, strlen(s) }; }

static void on_adapter(WGPURequestAdapterStatus status, WGPUAdapter adapter, WGPUStringView message,
                       void *request, void *unused) {
    (void)message; (void)unused;
    Request *r = request;
    r->done = true;
    if (status == WGPURequestAdapterStatus_Success) r->result = adapter;
}

static void on_device(WGPURequestDeviceStatus status, WGPUDevice device, WGPUStringView message,
                      void *request, void *unused) {
    (void)message; (void)unused;
    Request *r = request;
    r->done = true;
    if (status == WGPURequestDeviceStatus_Success) r->result = device;
}

static void on_map(WGPUMapAsyncStatus status, WGPUStringView message, void *request, void *unused) {
    (void)message; (void)unused;
    Request *r = request;
    r->done = true;
    if (status == WGPUMapAsyncStatus_Success) r->result = request;
}

static void on_error(WGPUDevice const *device, WGPUErrorType type, WGPUStringView message,
                     void *gpu, void *unused) {
    (void)device; (void)unused;
    fprintf(stderr, "nx-native: wgpu error %d: %.*s\n", (int)type, (int)message.length, message.data);
    ((Gpu *)gpu)->failed = true;
}

static WGPURenderPipeline pipeline(Gpu *g, WGPUShaderModule module, WGPUPipelineLayout layout,
                                   const char *vertex, const char *fragment,
                                   const WGPUVertexBufferLayout *instances, WGPUTextureFormat format,
                                   bool additive, const WGPUDepthStencilState *depth) {
    WGPUBlendState blend = {
        .color = { WGPUBlendOperation_Add, WGPUBlendFactor_One, WGPUBlendFactor_One },
        .alpha = { WGPUBlendOperation_Add, WGPUBlendFactor_One, WGPUBlendFactor_One },
    };
    WGPUColorTargetState target = WGPU_COLOR_TARGET_STATE_INIT;
    target.format = format;
    target.writeMask = WGPUColorWriteMask_All;
    if (additive) target.blend = &blend;
    WGPUFragmentState frag = WGPU_FRAGMENT_STATE_INIT;
    frag.module = module;
    frag.entryPoint = text(fragment);
    frag.targetCount = 1;
    frag.targets = &target;
    WGPURenderPipelineDescriptor d = WGPU_RENDER_PIPELINE_DESCRIPTOR_INIT;
    d.layout = layout;
    d.vertex.module = module;
    d.vertex.entryPoint = text(vertex);
    if (instances) {
        d.vertex.bufferCount = 1;
        d.vertex.buffers = instances;
        d.primitive.topology = WGPUPrimitiveTopology_TriangleStrip;
    }
    d.fragment = &frag;
    d.depthStencil = depth;
    return wgpuDeviceCreateRenderPipeline(g->device, &d);
}

static void build_pipelines(Gpu *g) {
    WGPUShaderSourceWGSL wgsl = WGPU_SHADER_SOURCE_WGSL_INIT;
    wgsl.code = (WGPUStringView){ SHADER, sizeof SHADER };
    WGPUShaderModuleDescriptor md = WGPU_SHADER_MODULE_DESCRIPTOR_INIT;
    md.nextInChain = &wgsl.chain;
    WGPUShaderModule module = wgpuDeviceCreateShaderModule(g->device, &md);

    WGPUBindGroupLayoutEntry entry = WGPU_BIND_GROUP_LAYOUT_ENTRY_INIT;
    entry.binding = 0;
    entry.visibility = WGPUShaderStage_Vertex | WGPUShaderStage_Fragment;
    entry.buffer.type = WGPUBufferBindingType_Uniform;
    WGPUBindGroupLayoutDescriptor bld = WGPU_BIND_GROUP_LAYOUT_DESCRIPTOR_INIT;
    bld.entryCount = 1;
    bld.entries = &entry;
    WGPUBindGroupLayout group_layout = wgpuDeviceCreateBindGroupLayout(g->device, &bld);
    WGPUPipelineLayoutDescriptor pld = WGPU_PIPELINE_LAYOUT_DESCRIPTOR_INIT;
    pld.bindGroupLayoutCount = 1;
    pld.bindGroupLayouts = &group_layout;
    WGPUPipelineLayout layout = wgpuDeviceCreatePipelineLayout(g->device, &pld);

    WGPUBufferDescriptor ud = WGPU_BUFFER_DESCRIPTOR_INIT;
    ud.usage = WGPUBufferUsage_Uniform | WGPUBufferUsage_CopyDst;
    ud.size = UNIFORM_BYTES;
    g->uniform = wgpuDeviceCreateBuffer(g->device, &ud);
    WGPUBindGroupEntry bound = WGPU_BIND_GROUP_ENTRY_INIT;
    bound.binding = 0;
    bound.buffer = g->uniform;
    bound.size = UNIFORM_BYTES;
    WGPUBindGroupDescriptor bgd = WGPU_BIND_GROUP_DESCRIPTOR_INIT;
    bgd.layout = group_layout;
    bgd.entryCount = 1;
    bgd.entries = &bound;
    g->uniform_group = wgpuDeviceCreateBindGroup(g->device, &bgd);

    WGPUVertexAttribute point_attrs[2] = {
        { .format = WGPUVertexFormat_Float32x3, .offset = 0, .shaderLocation = 0 },
        { .format = WGPUVertexFormat_Uint8x4, .offset = 12, .shaderLocation = 1 },
    };
    WGPUVertexBufferLayout point_layout = WGPU_VERTEX_BUFFER_LAYOUT_INIT;
    point_layout.stepMode = WGPUVertexStepMode_Instance;
    point_layout.arrayStride = POINT_BYTES;
    point_layout.attributeCount = 2;
    point_layout.attributes = point_attrs;
    WGPUVertexAttribute line_attrs[3] = {
        { .format = WGPUVertexFormat_Float32x2, .offset = 0, .shaderLocation = 0 },
        { .format = WGPUVertexFormat_Float32x2, .offset = 8, .shaderLocation = 1 },
        { .format = WGPUVertexFormat_Uint8x4, .offset = 16, .shaderLocation = 2 },
    };
    WGPUVertexBufferLayout line_layout = WGPU_VERTEX_BUFFER_LAYOUT_INIT;
    line_layout.stepMode = WGPUVertexStepMode_Instance;
    line_layout.arrayStride = LINE_BYTES;
    line_layout.attributeCount = 3;
    line_layout.attributes = line_attrs;

    WGPUDepthStencilState nearest = WGPU_DEPTH_STENCIL_STATE_INIT;
    nearest.format = WGPUTextureFormat_Depth32Float;
    nearest.depthWriteEnabled = WGPUOptionalBool_True;
    // Strictly greater: at equal depth the first instance drawn, the lower index, stays.
    nearest.depthCompare = WGPUCompareFunction_Greater;
    // Glow sits at depth 0, so it passes only where no disc was drawn.
    WGPUDepthStencilState uncovered = nearest;
    uncovered.depthWriteEnabled = WGPUOptionalBool_False;
    uncovered.depthCompare = WGPUCompareFunction_GreaterEqual;
    // Lines cross in front of discs.
    WGPUDepthStencilState over = uncovered;
    over.depthCompare = WGPUCompareFunction_Always;

    g->disc = pipeline(g, module, layout, "disc_vs", "disc_fs", &point_layout,
                       WGPUTextureFormat_RGBA8Unorm, false, &nearest);
    g->glow = pipeline(g, module, layout, "glow_vs", "glow_fs", &point_layout,
                       WGPUTextureFormat_RGBA16Float, true, &uncovered);
    g->line = pipeline(g, module, layout, "line_vs", "line_fs", &line_layout,
                       WGPUTextureFormat_RGBA16Float, true, &over);
    g->tone = pipeline(g, module, NULL, "full_vs", "tone_fs", NULL,
                       WGPUTextureFormat_RGBA8Unorm, false, NULL);

    // The image pass reads the baked texels from a storage buffer beside the uniforms.
    WGPUBindGroupLayoutEntry stored = WGPU_BIND_GROUP_LAYOUT_ENTRY_INIT;
    stored.binding = 0;
    stored.visibility = WGPUShaderStage_Fragment;
    stored.buffer.type = WGPUBufferBindingType_ReadOnlyStorage;
    bld.entries = &stored;
    g->texel_layout = wgpuDeviceCreateBindGroupLayout(g->device, &bld);
    WGPUBindGroupLayout both[2] = { group_layout, g->texel_layout };
    pld.bindGroupLayoutCount = 2;
    pld.bindGroupLayouts = both;
    WGPUPipelineLayout image_layout = wgpuDeviceCreatePipelineLayout(g->device, &pld);
    WGPUVertexAttribute quad_attrs[5] = {
        { .format = WGPUVertexFormat_Float32x4, .offset = 0, .shaderLocation = 0 },
        { .format = WGPUVertexFormat_Float32x4, .offset = 16, .shaderLocation = 1 },
        { .format = WGPUVertexFormat_Float32x4, .offset = 32, .shaderLocation = 2 },
        { .format = WGPUVertexFormat_Float32x2, .offset = 48, .shaderLocation = 3 },
        { .format = WGPUVertexFormat_Uint32x2, .offset = 56, .shaderLocation = 4 },
    };
    WGPUVertexBufferLayout quad_layout = WGPU_VERTEX_BUFFER_LAYOUT_INIT;
    quad_layout.stepMode = WGPUVertexStepMode_Instance;
    quad_layout.arrayStride = QUAD_BYTES;
    quad_layout.attributeCount = 5;
    quad_layout.attributes = quad_attrs;
    g->image = pipeline(g, module, image_layout, "image_vs", "image_fs", &quad_layout,
                        WGPUTextureFormat_RGBA16Float, true, &uncovered);
    wgpuPipelineLayoutRelease(image_layout);

    wgpuPipelineLayoutRelease(layout);
    wgpuBindGroupLayoutRelease(group_layout);
    wgpuShaderModuleRelease(module);
}

static void release_targets(Gpu *g) {
    if (!g->width) return;
    wgpuBindGroupRelease(g->tone_group);
    WGPUTextureView views[] = { g->disc_view, g->depth_view, g->acc_view, g->out_view };
    WGPUTexture textures[] = { g->disc_tex, g->depth_tex, g->acc_tex, g->out_tex };
    for (int i = 0; i < 4; i++) {
        wgpuTextureViewRelease(views[i]);
        wgpuTextureDestroy(textures[i]);
        wgpuTextureRelease(textures[i]);
    }
    g->width = g->height = 0;
}

static WGPUTexture target(Gpu *g, uint32_t w, uint32_t h, WGPUTextureFormat format,
                          WGPUTextureUsage usage, WGPUTextureView *view) {
    WGPUTextureDescriptor d = WGPU_TEXTURE_DESCRIPTOR_INIT;
    d.size = (WGPUExtent3D){ w, h, 1 };
    d.format = format;
    d.usage = usage;
    WGPUTexture t = wgpuDeviceCreateTexture(g->device, &d);
    *view = wgpuTextureCreateView(t, NULL);
    return t;
}

static uint32_t row_bytes(uint32_t width) { return (width * 4 + 255) / 256 * 256; }

static void grow(Gpu *g, Grown *b, uint64_t size, WGPUBufferUsage usage) {
    if (b->buffer && b->size >= size) return;
    if (b->buffer) {
        wgpuBufferDestroy(b->buffer);
        wgpuBufferRelease(b->buffer);
    }
    WGPUBufferDescriptor d = WGPU_BUFFER_DESCRIPTOR_INIT;
    d.usage = usage;
    d.size = size;
    b->buffer = wgpuDeviceCreateBuffer(g->device, &d);
    b->size = size;
}

static void size_targets(Gpu *g, uint32_t w, uint32_t h) {
    if (g->width == w && g->height == h) return;
    release_targets(g);
    WGPUTextureUsage sampled = WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_TextureBinding;
    g->disc_tex = target(g, w, h, WGPUTextureFormat_RGBA8Unorm, sampled, &g->disc_view);
    g->acc_tex = target(g, w, h, WGPUTextureFormat_RGBA16Float, sampled, &g->acc_view);
    g->depth_tex = target(g, w, h, WGPUTextureFormat_Depth32Float, WGPUTextureUsage_RenderAttachment,
                          &g->depth_view);
    g->out_tex = target(g, w, h, WGPUTextureFormat_RGBA8Unorm,
                        WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_CopySrc, &g->out_view);
    WGPUBindGroupEntry entries[2] = { WGPU_BIND_GROUP_ENTRY_INIT, WGPU_BIND_GROUP_ENTRY_INIT };
    entries[0].binding = 0;
    entries[0].textureView = g->acc_view;
    entries[1].binding = 1;
    entries[1].textureView = g->disc_view;
    WGPUBindGroupLayout layout = wgpuRenderPipelineGetBindGroupLayout(g->tone, 0);
    WGPUBindGroupDescriptor d = WGPU_BIND_GROUP_DESCRIPTOR_INIT;
    d.layout = layout;
    d.entryCount = 2;
    d.entries = entries;
    g->tone_group = wgpuDeviceCreateBindGroup(g->device, &d);
    wgpuBindGroupLayoutRelease(layout);
    g->width = w;
    g->height = h;
}

static bool finish_read(Gpu *g, Readback *r, uint8_t *rgba, size_t rgba_len);

void nx_gpu_close(uint64_t handle) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (!g) return;
    // A map still pending would call back into `g`.
    if (g->device && !g->failed) {
        for (int i = 0; i < 2; i++) finish_read(g, &g->readback[i], NULL, 0);
    }
    release_targets(g);
    Grown *buffers[] = { &g->points, &g->lines, &g->quads, &g->texels, &g->readback[0].buffer,
                         &g->readback[1].buffer };
    for (int i = 0; i < 6; i++) {
        if (buffers[i]->buffer) wgpuBufferRelease(buffers[i]->buffer);
    }
    if (g->texel_group) wgpuBindGroupRelease(g->texel_group);
    if (g->device) {
        wgpuBindGroupRelease(g->uniform_group);
        wgpuBufferRelease(g->uniform);
        wgpuBindGroupLayoutRelease(g->texel_layout);
        wgpuRenderPipelineRelease(g->disc);
        wgpuRenderPipelineRelease(g->glow);
        wgpuRenderPipelineRelease(g->image);
        wgpuRenderPipelineRelease(g->line);
        wgpuRenderPipelineRelease(g->tone);
        wgpuQueueRelease(g->queue);
        wgpuDeviceRelease(g->device);
    }
    if (g->adapter) wgpuAdapterRelease(g->adapter);
    if (g->instance) wgpuInstanceRelease(g->instance);
    free(g);
}

// 0 when there is no usable adapter. A software adapter (lavapipe) counts only with
// `allow_software`: it is slower than the CPU renderer. `name` gets the adapter's name,
// NUL-padded.
uint64_t nx_gpu_open(uint32_t allow_software, uint8_t *name, size_t name_len) {
    Gpu *g = calloc(1, sizeof *g);
    if (!g) return 0;
    WGPUInstanceExtras extras = { .chain = { .sType = (WGPUSType)WGPUSType_InstanceExtras },
                                  .backends = WGPUInstanceBackend_Vulkan };
    WGPUInstanceDescriptor id = WGPU_INSTANCE_DESCRIPTOR_INIT;
    id.nextInChain = &extras.chain;
    g->instance = wgpuCreateInstance(&id);
    if (!g->instance) goto none;

    Request adapter = { 0 };
    WGPURequestAdapterOptions options = WGPU_REQUEST_ADAPTER_OPTIONS_INIT;
    options.powerPreference = WGPUPowerPreference_HighPerformance;
    wgpuInstanceRequestAdapter(g->instance, &options, (WGPURequestAdapterCallbackInfo){
        .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_adapter, .userdata1 = &adapter });
    while (!adapter.done) wgpuInstanceProcessEvents(g->instance);
    g->adapter = adapter.result;
    if (!g->adapter) goto none;
    WGPUAdapterInfo info = WGPU_ADAPTER_INFO_INIT;
    wgpuAdapterGetInfo(g->adapter, &info);
    bool software = info.adapterType == WGPUAdapterType_CPU;
    if (name_len) {
        size_t n = info.device.length < name_len ? info.device.length : name_len;
        memset(name, 0, name_len);
        memcpy(name, info.device.data, n);
    }
    wgpuAdapterInfoFreeMembers(info);
    if (software && !allow_software) goto none;

    Request device = { 0 };
    WGPUDeviceDescriptor dd = WGPU_DEVICE_DESCRIPTOR_INIT;
    dd.uncapturedErrorCallbackInfo.callback = on_error;
    dd.uncapturedErrorCallbackInfo.userdata1 = g;
    wgpuAdapterRequestDevice(g->adapter, &dd, (WGPURequestDeviceCallbackInfo){
        .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_device, .userdata1 = &device });
    while (!device.done) wgpuInstanceProcessEvents(g->instance);
    g->device = device.result;
    if (!g->device) goto none;
    g->queue = wgpuDeviceGetQueue(g->device);
    build_pipelines(g);
    if (g->failed) goto none;
    return (uint64_t)(uintptr_t)g;
none:
    nx_gpu_close((uint64_t)(uintptr_t)g);
    return 0;
}

// Replaces the point instances: x, y, z as f32 and r, g, b, size class as bytes. 0 on success.
int32_t nx_gpu_points(uint64_t handle, const void *points, size_t count) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed) return -1;
    g->point_count = (uint32_t)count;
    if (!count) return 0;
    grow(g, &g->points, count * POINT_BYTES, WGPUBufferUsage_Vertex | WGPUBufferUsage_CopyDst);
    wgpuQueueWriteBuffer(g->queue, g->points.buffer, 0, points, count * POINT_BYTES);
    return g->failed ? -1 : 0;
}

// Replaces the baked texels, four floats each. 0 on success.
int32_t nx_gpu_texels(uint64_t handle, const float *texels, size_t floats) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed) return -1;
    if (!floats) return 0;
    uint64_t bytes = floats * sizeof *texels;
    uint64_t held = g->texels.size;
    grow(g, &g->texels, bytes, WGPUBufferUsage_Storage | WGPUBufferUsage_CopyDst);
    wgpuQueueWriteBuffer(g->queue, g->texels.buffer, 0, texels, bytes);
    // A buffer is only replaced by a larger one, so its size says whether the bind group is stale.
    if (g->texels.size != held) {
        if (g->texel_group) wgpuBindGroupRelease(g->texel_group);
        WGPUBindGroupEntry bound = WGPU_BIND_GROUP_ENTRY_INIT;
        bound.binding = 0;
        bound.buffer = g->texels.buffer;
        bound.size = g->texels.size;
        WGPUBindGroupDescriptor d = WGPU_BIND_GROUP_DESCRIPTOR_INIT;
        d.layout = g->texel_layout;
        d.entryCount = 1;
        d.entries = &bound;
        g->texel_group = wgpuDeviceCreateBindGroup(g->device, &d);
    }
    return g->failed ? -1 : 0;
}

static void write_instances(Gpu *g, Grown *b, const void *data, size_t count, size_t stride) {
    if (!count) return;
    grow(g, b, count * stride, WGPUBufferUsage_Vertex | WGPUBufferUsage_CopyDst);
    wgpuQueueWriteBuffer(g->queue, b->buffer, 0, data, count * stride);
}

// Sends what changes every frame: the uniforms, the projected lines and the image quads.
int32_t nx_gpu_frame(uint64_t handle, const void *uniform, const void *lines, size_t line_count,
                     const void *quads, size_t quad_count) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed) return -1;
    wgpuQueueWriteBuffer(g->queue, g->uniform, 0, uniform, UNIFORM_BYTES);
    g->line_count = (uint32_t)line_count;
    g->quad_count = (uint32_t)quad_count;
    write_instances(g, &g->lines, lines, line_count, LINE_BYTES);
    write_instances(g, &g->quads, quads, quad_count, QUAD_BYTES);
    return g->failed ? -1 : 0;
}

static WGPURenderPassEncoder begin(WGPUCommandEncoder encoder, WGPUTextureView color,
                                   WGPUTextureView depth, bool clear_depth) {
    WGPURenderPassColorAttachment c = WGPU_RENDER_PASS_COLOR_ATTACHMENT_INIT;
    c.view = color;
    c.loadOp = WGPULoadOp_Clear;
    c.storeOp = WGPUStoreOp_Store;
    WGPURenderPassDepthStencilAttachment z = WGPU_RENDER_PASS_DEPTH_STENCIL_ATTACHMENT_INIT;
    z.view = depth;
    z.depthLoadOp = clear_depth ? WGPULoadOp_Clear : WGPULoadOp_Load;
    z.depthStoreOp = WGPUStoreOp_Store;
    z.depthClearValue = 0.0f;
    WGPURenderPassDescriptor d = WGPU_RENDER_PASS_DESCRIPTOR_INIT;
    d.colorAttachmentCount = 1;
    d.colorAttachments = &c;
    if (depth) d.depthStencilAttachment = &z;
    return wgpuCommandEncoderBeginRenderPass(encoder, &d);
}

static void end(WGPURenderPassEncoder pass) {
    wgpuRenderPassEncoderEnd(pass);
    wgpuRenderPassEncoderRelease(pass);
}

static void draw_instances(WGPURenderPassEncoder pass, WGPURenderPipeline pipe, WGPUBindGroup group,
                           const Grown *buffer, uint64_t bytes, uint32_t count) {
    if (!count) return;
    wgpuRenderPassEncoderSetPipeline(pass, pipe);
    wgpuRenderPassEncoderSetBindGroup(pass, 0, group, 0, NULL);
    wgpuRenderPassEncoderSetVertexBuffer(pass, 0, buffer->buffer, 0, bytes);
    wgpuRenderPassEncoderDraw(pass, 4, count, 0, 0);
}

// The point instances in `ranges`, pairs of first instance and count.
static void draw_ranges(Gpu *g, WGPURenderPassEncoder pass, WGPURenderPipeline pipe,
                        const uint32_t *ranges, size_t range_count) {
    if (!g->point_count) return;
    wgpuRenderPassEncoderSetPipeline(pass, pipe);
    wgpuRenderPassEncoderSetBindGroup(pass, 0, g->uniform_group, 0, NULL);
    wgpuRenderPassEncoderSetVertexBuffer(pass, 0, g->points.buffer, 0,
                                         (uint64_t)g->point_count * POINT_BYTES);
    for (size_t i = 0; i < range_count; i++) {
        wgpuRenderPassEncoderDraw(pass, 4, ranges[2 * i + 1], 0, ranges[2 * i]);
    }
}

// Unmaps `r` once its image is here, copying it into `rgba` first when that has its size.
static bool finish_read(Gpu *g, Readback *r, uint8_t *rgba, size_t rgba_len) {
    if (!r->pending) return false;
    // Waits for this submission only, not for a frame submitted after it.
    while (!r->mapped.done) wgpuDevicePoll(g->device, true, &r->submission);
    r->pending = false;
    if (!r->mapped.result) return false;
    uint32_t row = row_bytes(r->width);
    bool wanted = rgba_len == (size_t)r->width * r->height * 4;
    if (wanted) {
        const uint8_t *from =
            wgpuBufferGetConstMappedRange(r->buffer.buffer, 0, (size_t)row * r->height);
        for (uint32_t y = 0; y < r->height; y++) {
            memcpy(rgba + (size_t)y * r->width * 4, from + (size_t)y * row, (size_t)r->width * 4);
        }
    }
    wgpuBufferUnmap(r->buffer.buffer);
    return wanted || !rgba_len;
}

// Draws the point ranges with the last `nx_gpu_frame` at w x h and starts copying the image back.
// Returns the slot to give `nx_gpu_read`, or -1.
int32_t nx_gpu_submit(uint64_t handle, const uint32_t *ranges, size_t range_count, uint32_t w,
                      uint32_t h) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed) return -1;
    size_targets(g, w, h);
    int32_t slot = (int32_t)g->next_readback;
    Readback *r = &g->readback[slot];
    finish_read(g, r, NULL, 0);
    uint32_t row = row_bytes(w);
    grow(g, &r->buffer, (uint64_t)row * h, WGPUBufferUsage_MapRead | WGPUBufferUsage_CopyDst);

    WGPUCommandEncoder encoder = wgpuDeviceCreateCommandEncoder(g->device, NULL);
    WGPURenderPassEncoder pass = begin(encoder, g->disc_view, g->depth_view, true);
    draw_ranges(g, pass, g->disc, ranges, range_count);
    end(pass);
    pass = begin(encoder, g->acc_view, g->depth_view, false);
    draw_ranges(g, pass, g->glow, ranges, range_count);
    if (g->quad_count && g->texel_group) {
        wgpuRenderPassEncoderSetBindGroup(pass, 1, g->texel_group, 0, NULL);
        draw_instances(pass, g->image, g->uniform_group, &g->quads,
                       (uint64_t)g->quad_count * QUAD_BYTES, g->quad_count);
    }
    draw_instances(pass, g->line, g->uniform_group, &g->lines,
                   (uint64_t)g->line_count * LINE_BYTES, g->line_count);
    end(pass);
    pass = begin(encoder, g->out_view, NULL, false);
    wgpuRenderPassEncoderSetPipeline(pass, g->tone);
    wgpuRenderPassEncoderSetBindGroup(pass, 0, g->tone_group, 0, NULL);
    wgpuRenderPassEncoderDraw(pass, 3, 1, 0, 0);
    end(pass);

    WGPUTexelCopyTextureInfo source = WGPU_TEXEL_COPY_TEXTURE_INFO_INIT;
    source.texture = g->out_tex;
    WGPUTexelCopyBufferInfo destination = WGPU_TEXEL_COPY_BUFFER_INFO_INIT;
    destination.buffer = r->buffer.buffer;
    destination.layout.bytesPerRow = row;
    destination.layout.rowsPerImage = h;
    WGPUExtent3D extent = { w, h, 1 };
    wgpuCommandEncoderCopyTextureToBuffer(encoder, &source, &destination, &extent);
    WGPUCommandBuffer commands = wgpuCommandEncoderFinish(encoder, NULL);
    r->submission = wgpuQueueSubmitForIndex(g->queue, 1, &commands);
    wgpuCommandBufferRelease(commands);
    wgpuCommandEncoderRelease(encoder);
    if (g->failed) return -1;

    r->width = w;
    r->height = h;
    r->mapped = (Request){ 0 };
    r->pending = true;
    wgpuBufferMapAsync(r->buffer.buffer, WGPUMapMode_Read, 0, (size_t)row * h,
                       (WGPUBufferMapCallbackInfo){ .mode = WGPUCallbackMode_AllowProcessEvents,
                                                    .callback = on_map, .userdata1 = &r->mapped });
    g->next_readback ^= 1;
    return slot;
}

// Waits for the image in `slot` and copies it into `rgba`, which must be of its size. With an
// empty `rgba` the image is dropped. 0 on success.
int32_t nx_gpu_read(uint64_t handle, int32_t slot, uint8_t *rgba, size_t rgba_len) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed || slot < 0 || slot > 1) return -1;
    bool ok = finish_read(g, &g->readback[slot], rgba, rgba_len);
    return ok && !g->failed ? 0 : -1;
}
