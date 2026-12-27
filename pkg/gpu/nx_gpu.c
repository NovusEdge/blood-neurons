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
    WGPUInstance instance;
    WGPUAdapter adapter;
    WGPUDevice device;
    WGPUQueue queue;
    WGPURenderPipeline disc, glow, line, tone;
    WGPUBuffer uniform;
    WGPUBindGroup uniform_group;
    Grown points, lines, readback;
    uint32_t point_count;
    uint32_t width, height;
    WGPUTexture disc_tex, depth_tex, acc_tex, out_tex;
    WGPUTextureView disc_view, depth_view, acc_view, out_view;
    WGPUBindGroup tone_group;
    // Set by the device's error callbacks; every later call fails.
    bool failed;
} Gpu;

enum { UNIFORM_BYTES = 112, POINT_BYTES = 16, LINE_BYTES = 20 };

static WGPUStringView text(const char *s) { return (WGPUStringView){ s, strlen(s) }; }

typedef struct {
    bool done;
    void *result;
} Request;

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
    grow(g, &g->readback, (uint64_t)row_bytes(w) * h, WGPUBufferUsage_MapRead | WGPUBufferUsage_CopyDst);
    g->width = w;
    g->height = h;
}

void nx_gpu_close(uint64_t handle) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (!g) return;
    release_targets(g);
    Grown *buffers[] = { &g->points, &g->lines, &g->readback };
    for (int i = 0; i < 3; i++) {
        if (buffers[i]->buffer) wgpuBufferRelease(buffers[i]->buffer);
    }
    if (g->device) {
        wgpuBindGroupRelease(g->uniform_group);
        wgpuBufferRelease(g->uniform);
        wgpuRenderPipelineRelease(g->disc);
        wgpuRenderPipelineRelease(g->glow);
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

// Draws the uploaded points and `line_count` projected lines at w x h into `rgba`. 0 on success.
int32_t nx_gpu_render(uint64_t handle, const void *uniform, const void *lines, size_t line_count,
                      uint32_t w, uint32_t h, uint8_t *rgba, size_t rgba_len) {
    Gpu *g = (Gpu *)(uintptr_t)handle;
    if (g->failed || rgba_len != (size_t)w * h * 4) return -1;
    size_targets(g, w, h);
    wgpuQueueWriteBuffer(g->queue, g->uniform, 0, uniform, UNIFORM_BYTES);
    if (line_count) {
        grow(g, &g->lines, line_count * LINE_BYTES, WGPUBufferUsage_Vertex | WGPUBufferUsage_CopyDst);
        wgpuQueueWriteBuffer(g->queue, g->lines.buffer, 0, lines, line_count * LINE_BYTES);
    }
    uint64_t point_bytes = (uint64_t)g->point_count * POINT_BYTES;

    WGPUCommandEncoder encoder = wgpuDeviceCreateCommandEncoder(g->device, NULL);
    WGPURenderPassEncoder pass = begin(encoder, g->disc_view, g->depth_view, true);
    draw_instances(pass, g->disc, g->uniform_group, &g->points, point_bytes, g->point_count);
    end(pass);
    pass = begin(encoder, g->acc_view, g->depth_view, false);
    draw_instances(pass, g->glow, g->uniform_group, &g->points, point_bytes, g->point_count);
    draw_instances(pass, g->line, g->uniform_group, &g->lines, line_count * LINE_BYTES,
                   (uint32_t)line_count);
    end(pass);
    pass = begin(encoder, g->out_view, NULL, false);
    wgpuRenderPassEncoderSetPipeline(pass, g->tone);
    wgpuRenderPassEncoderSetBindGroup(pass, 0, g->tone_group, 0, NULL);
    wgpuRenderPassEncoderDraw(pass, 3, 1, 0, 0);
    end(pass);

    uint32_t row = row_bytes(w);
    WGPUTexelCopyTextureInfo source = WGPU_TEXEL_COPY_TEXTURE_INFO_INIT;
    source.texture = g->out_tex;
    WGPUTexelCopyBufferInfo destination = WGPU_TEXEL_COPY_BUFFER_INFO_INIT;
    destination.buffer = g->readback.buffer;
    destination.layout.bytesPerRow = row;
    destination.layout.rowsPerImage = h;
    WGPUExtent3D extent = { w, h, 1 };
    wgpuCommandEncoderCopyTextureToBuffer(encoder, &source, &destination, &extent);
    WGPUCommandBuffer commands = wgpuCommandEncoderFinish(encoder, NULL);
    wgpuQueueSubmit(g->queue, 1, &commands);
    wgpuCommandBufferRelease(commands);
    wgpuCommandEncoderRelease(encoder);
    if (g->failed) return -1;

    Request mapped = { 0 };
    size_t size = (size_t)row * h;
    wgpuBufferMapAsync(g->readback.buffer, WGPUMapMode_Read, 0, size, (WGPUBufferMapCallbackInfo){
        .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_map, .userdata1 = &mapped });
    while (!mapped.done) wgpuDevicePoll(g->device, true, NULL);
    if (!mapped.result) return -1;
    const uint8_t *from = wgpuBufferGetConstMappedRange(g->readback.buffer, 0, size);
    for (uint32_t y = 0; y < h; y++) memcpy(rgba + (size_t)y * w * 4, from + (size_t)y * row, (size_t)w * 4);
    wgpuBufferUnmap(g->readback.buffer);
    return g->failed ? -1 : 0;
}
