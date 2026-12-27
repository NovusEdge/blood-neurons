// Spike probe for gpu-render.md: an offscreen wgpu-native point pass with CPU readback,
// the native path that needs no pkg/ui patch. Run from the repo root:
//   clang -O2 docs/spikes/gpu-render-probe.c -lwgpu_native -lm -o "$OUT/probe" && "$OUT/probe" "$OUT"
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <webgpu/webgpu.h>
#include <webgpu/wgpu.h>

enum { W = 940, H = 676, POINTS = 294912, FRAMES = 300, ROW = (W * 4 + 255) / 256 * 256 };

static const char *SHADER =
    "struct U { yaw: f32, pad0: f32, pad1: f32, pad2: f32 }\n"
    "@group(0) @binding(0) var<uniform> u: U;\n"
    "@group(0) @binding(1) var<storage, read> pts: array<vec4f>;\n"
    "struct V { @builtin(position) p: vec4f, @location(0) uv: vec2f, @location(1) c: vec3f }\n"
    "@vertex fn vs(@builtin(vertex_index) v: u32, @builtin(instance_index) i: u32) -> V {\n"
    "  let k = array<vec2f, 6>(vec2f(-1,-1), vec2f(1,-1), vec2f(-1,1), vec2f(-1,1), vec2f(1,-1), vec2f(1,1));\n"
    "  let q = pts[i].xyz; let s = sin(u.yaw); let c = cos(u.yaw);\n"
    "  let r = vec3f(c * q.x + s * q.z, q.y, c * q.z - s * q.x);\n"
    "  let z = 3.0 - r.z; let f = 2.2;\n"
    "  var o: V; let px = vec2f(f * r.x * 676.0 / 940.0, f * r.y) / z;\n"
    "  o.p = vec4f(px + k[v] * vec2f(2.0 / 940.0, 2.0 / 676.0) * 3.0, clamp(z / 6.0, 0.0, 1.0), 1.0);\n"
    "  o.uv = k[v]; o.c = vec3f(0.2, 0.5, 0.9); return o;\n"
    "}\n"
    "@fragment fn glow(i: V) -> @location(0) vec4f {\n"
    "  return vec4f(i.c * exp(-4.0 * dot(i.uv, i.uv)) * 0.25, 1.0);\n"
    "}\n"
    "struct S { @location(0) c: vec4f, @builtin(frag_depth) d: f32 }\n"
    "@fragment fn sphere(i: V) -> S {\n"
    "  let d2 = dot(i.uv, i.uv); if (d2 > 1.0) { discard; }\n"
    "  let nz = sqrt(1.0 - d2); let l = max(dot(vec3f(i.uv, nz), normalize(vec3f(-0.4, 0.6, 0.7))), 0.0);\n"
    "  var o: S; o.c = vec4f(i.c * (0.3 + 0.7 * l) + pow(l, 24.0) * 0.4, 1.0);\n"
    "  o.d = i.p.z - nz * 0.001; return o;\n"
    "}\n"
    "@group(0) @binding(0) var acc: texture_2d<f32>;\n"
    "@vertex fn full(@builtin(vertex_index) v: u32) -> @builtin(position) vec4f {\n"
    "  return vec4f(f32((v << 1u) & 2u) * 2.0 - 1.0, f32(v & 2u) * 2.0 - 1.0, 0.0, 1.0);\n"
    "}\n"
    "@fragment fn tone(@builtin(position) p: vec4f) -> @location(0) vec4f {\n"
    "  return vec4f(1.0 - exp(-textureLoad(acc, vec2i(p.xy), 0).rgb), 1.0);\n"
    "}\n";

static WGPUStringView sv(const char *s) { return (WGPUStringView){ s, strlen(s) }; }

static void on_adapter(WGPURequestAdapterStatus st, WGPUAdapter a, WGPUStringView m, void *u1, void *u2) {
    (void)st; (void)m; (void)u2; *(WGPUAdapter *)u1 = a;
}
static void on_device(WGPURequestDeviceStatus st, WGPUDevice d, WGPUStringView m, void *u1, void *u2) {
    (void)st; (void)m; (void)u2; *(WGPUDevice *)u1 = d;
}
static void on_map(WGPUMapAsyncStatus st, WGPUStringView m, void *u1, void *u2) {
    (void)m; (void)u2; *(int *)u1 = st == WGPUMapAsyncStatus_Success ? 1 : -1;
}
static void on_error(WGPUDevice const *d, WGPUErrorType t, WGPUStringView m, void *u1, void *u2) {
    (void)d; (void)u1; (void)u2;
    fprintf(stderr, "wgpu error %d: %.*s\n", t, (int)m.length, m.data);
    exit(1);
}

static double now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static int by_value(const void *a, const void *b) {
    double d = *(const double *)a - *(const double *)b;
    return d < 0 ? -1 : d > 0;
}

static WGPUTexture texture(WGPUDevice dev, WGPUTextureFormat fmt, WGPUTextureUsage usage) {
    WGPUTextureDescriptor d = WGPU_TEXTURE_DESCRIPTOR_INIT;
    d.size = (WGPUExtent3D){ W, H, 1 };
    d.format = fmt;
    d.usage = usage;
    return wgpuDeviceCreateTexture(dev, &d);
}

static WGPURenderPipeline pipeline(WGPUDevice dev, WGPUShaderModule m, const char *vs, const char *fs,
                                   WGPUTextureFormat fmt, bool additive, bool depth) {
    WGPUBlendState blend = {
        .color = { WGPUBlendOperation_Add, WGPUBlendFactor_One, WGPUBlendFactor_One },
        .alpha = { WGPUBlendOperation_Add, WGPUBlendFactor_One, WGPUBlendFactor_One },
    };
    WGPUColorTargetState target = WGPU_COLOR_TARGET_STATE_INIT;
    target.format = fmt;
    target.writeMask = WGPUColorWriteMask_All;
    if (additive) target.blend = &blend;
    WGPUFragmentState frag = WGPU_FRAGMENT_STATE_INIT;
    frag.module = m;
    frag.entryPoint = sv(fs);
    frag.targetCount = 1;
    frag.targets = &target;
    WGPUDepthStencilState ds = WGPU_DEPTH_STENCIL_STATE_INIT;
    ds.format = WGPUTextureFormat_Depth32Float;
    ds.depthWriteEnabled = WGPUOptionalBool_True;
    ds.depthCompare = WGPUCompareFunction_Less;
    WGPURenderPipelineDescriptor d = WGPU_RENDER_PIPELINE_DESCRIPTOR_INIT;
    d.vertex.module = m;
    d.vertex.entryPoint = sv(vs);
    d.fragment = &frag;
    if (depth) d.depthStencil = &ds;
    return wgpuDeviceCreateRenderPipeline(dev, &d);
}

static WGPURenderPassEncoder pass(WGPUCommandEncoder enc, WGPUTextureView color, WGPUTextureView depth) {
    WGPURenderPassColorAttachment c = WGPU_RENDER_PASS_COLOR_ATTACHMENT_INIT;
    c.view = color;
    c.loadOp = WGPULoadOp_Clear;
    c.storeOp = WGPUStoreOp_Store;
    WGPURenderPassDepthStencilAttachment z = WGPU_RENDER_PASS_DEPTH_STENCIL_ATTACHMENT_INIT;
    z.view = depth;
    z.depthLoadOp = WGPULoadOp_Clear;
    z.depthStoreOp = WGPUStoreOp_Store;
    z.depthClearValue = 1.0f;
    WGPURenderPassDescriptor d = WGPU_RENDER_PASS_DESCRIPTOR_INIT;
    d.colorAttachmentCount = 1;
    d.colorAttachments = &c;
    if (depth) d.depthStencilAttachment = &z;
    return wgpuCommandEncoderBeginRenderPass(enc, &d);
}

int main(int argc, char **argv) {
    const char *out = argc > 1 ? argv[1] : ".";
    WGPUInstance inst = wgpuCreateInstance(NULL);
    WGPUAdapter adapter = NULL;
    WGPUDevice dev = NULL;
    WGPURequestAdapterOptions opts = WGPU_REQUEST_ADAPTER_OPTIONS_INIT;
    opts.backendType = WGPUBackendType_Vulkan;
    wgpuInstanceRequestAdapter(inst, &opts, (WGPURequestAdapterCallbackInfo){
        .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_adapter, .userdata1 = &adapter });
    while (!adapter) wgpuInstanceProcessEvents(inst);
    WGPUAdapterInfo info = WGPU_ADAPTER_INFO_INIT;
    wgpuAdapterGetInfo(adapter, &info);
    printf("adapter: %.*s (%.*s)\n", (int)info.device.length, info.device.data,
           (int)info.description.length, info.description.data);
    WGPUDeviceDescriptor dd = WGPU_DEVICE_DESCRIPTOR_INIT;
    dd.uncapturedErrorCallbackInfo.callback = on_error;
    wgpuAdapterRequestDevice(adapter, &dd, (WGPURequestDeviceCallbackInfo){
        .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_device, .userdata1 = &dev });
    while (!dev) wgpuInstanceProcessEvents(inst);
    WGPUQueue queue = wgpuDeviceGetQueue(dev);

    WGPUShaderSourceWGSL wgsl = WGPU_SHADER_SOURCE_WGSL_INIT;
    wgsl.code = sv(SHADER);
    WGPUShaderModuleDescriptor md = WGPU_SHADER_MODULE_DESCRIPTOR_INIT;
    md.nextInChain = &wgsl.chain;
    WGPUShaderModule mod = wgpuDeviceCreateShaderModule(dev, &md);

    // 32 layers of 96 x 96 points, the shape of the Qwen3.5-4B map.
    float *pts = malloc(POINTS * 4 * sizeof(float));
    for (int i = 0; i < POINTS; i++) {
        pts[i * 4] = (i / 9216 - 15.5f) / 16.0f;
        pts[i * 4 + 1] = (i % 96 - 47.5f) / 60.0f;
        pts[i * 4 + 2] = (i / 96 % 96 - 47.5f) / 60.0f;
        pts[i * 4 + 3] = 1.0f;
    }
    WGPUBufferDescriptor bd = WGPU_BUFFER_DESCRIPTOR_INIT;
    bd.usage = WGPUBufferUsage_Storage | WGPUBufferUsage_CopyDst;
    bd.size = POINTS * 4 * sizeof(float);
    WGPUBuffer points = wgpuDeviceCreateBuffer(dev, &bd);
    wgpuQueueWriteBuffer(queue, points, 0, pts, bd.size);
    bd.usage = WGPUBufferUsage_Uniform | WGPUBufferUsage_CopyDst;
    bd.size = 16;
    WGPUBuffer uniform = wgpuDeviceCreateBuffer(dev, &bd);
    bd.usage = WGPUBufferUsage_MapRead | WGPUBufferUsage_CopyDst;
    bd.size = (uint64_t)ROW * H;
    WGPUBuffer readback = wgpuDeviceCreateBuffer(dev, &bd);

    WGPUTexture acc = texture(dev, WGPUTextureFormat_RGBA16Float,
                              WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_TextureBinding);
    WGPUTexture rgba = texture(dev, WGPUTextureFormat_RGBA8Unorm,
                               WGPUTextureUsage_RenderAttachment | WGPUTextureUsage_CopySrc);
    WGPUTexture zbuf = texture(dev, WGPUTextureFormat_Depth32Float, WGPUTextureUsage_RenderAttachment);
    WGPUTextureView acc_v = wgpuTextureCreateView(acc, NULL), rgba_v = wgpuTextureCreateView(rgba, NULL),
                    z_v = wgpuTextureCreateView(zbuf, NULL);

    WGPURenderPipeline glow = pipeline(dev, mod, "vs", "glow", WGPUTextureFormat_RGBA16Float, true, false);
    WGPURenderPipeline sphere = pipeline(dev, mod, "vs", "sphere", WGPUTextureFormat_RGBA8Unorm, false, true);
    WGPURenderPipeline tone = pipeline(dev, mod, "full", "tone", WGPUTextureFormat_RGBA8Unorm, false, false);

    WGPUBindGroupEntry pe[2] = { WGPU_BIND_GROUP_ENTRY_INIT, WGPU_BIND_GROUP_ENTRY_INIT };
    pe[0].binding = 0; pe[0].buffer = uniform; pe[0].size = 16;
    pe[1].binding = 1; pe[1].buffer = points; pe[1].size = POINTS * 4 * sizeof(float);
    WGPUBindGroupDescriptor bgd = WGPU_BIND_GROUP_DESCRIPTOR_INIT;
    bgd.entryCount = 2;
    bgd.entries = pe;
    bgd.layout = wgpuRenderPipelineGetBindGroupLayout(glow, 0);
    WGPUBindGroup glow_bg = wgpuDeviceCreateBindGroup(dev, &bgd);
    bgd.layout = wgpuRenderPipelineGetBindGroupLayout(sphere, 0);
    WGPUBindGroup sphere_bg = wgpuDeviceCreateBindGroup(dev, &bgd);
    WGPUBindGroupEntry te = WGPU_BIND_GROUP_ENTRY_INIT;
    te.textureView = acc_v;
    bgd.entryCount = 1;
    bgd.entries = &te;
    bgd.layout = wgpuRenderPipelineGetBindGroupLayout(tone, 0);
    WGPUBindGroup tone_bg = wgpuDeviceCreateBindGroup(dev, &bgd);

    uint8_t *frame = malloc((size_t)W * H * 4);
    static double ms[FRAMES];
    for (int mode = 0; mode < 2; mode++) {
        for (int n = 0; n < FRAMES; n++) {
            double start = now_ms();
            float u[4] = { n * 0.01f, 0, 0, 0 };
            wgpuQueueWriteBuffer(queue, uniform, 0, u, sizeof u);
            WGPUCommandEncoder enc = wgpuDeviceCreateCommandEncoder(dev, NULL);
            WGPURenderPassEncoder rp = mode == 0 ? pass(enc, acc_v, NULL) : pass(enc, rgba_v, z_v);
            wgpuRenderPassEncoderSetPipeline(rp, mode == 0 ? glow : sphere);
            wgpuRenderPassEncoderSetBindGroup(rp, 0, mode == 0 ? glow_bg : sphere_bg, 0, NULL);
            wgpuRenderPassEncoderDraw(rp, 6, POINTS, 0, 0);
            wgpuRenderPassEncoderEnd(rp);
            wgpuRenderPassEncoderRelease(rp);
            if (mode == 0) {
                rp = pass(enc, rgba_v, NULL);
                wgpuRenderPassEncoderSetPipeline(rp, tone);
                wgpuRenderPassEncoderSetBindGroup(rp, 0, tone_bg, 0, NULL);
                wgpuRenderPassEncoderDraw(rp, 3, 1, 0, 0);
                wgpuRenderPassEncoderEnd(rp);
                wgpuRenderPassEncoderRelease(rp);
            }
            WGPUTexelCopyTextureInfo src = WGPU_TEXEL_COPY_TEXTURE_INFO_INIT;
            src.texture = rgba;
            WGPUTexelCopyBufferInfo dst = WGPU_TEXEL_COPY_BUFFER_INFO_INIT;
            dst.buffer = readback;
            dst.layout.bytesPerRow = ROW;
            dst.layout.rowsPerImage = H;
            WGPUExtent3D ext = { W, H, 1 };
            wgpuCommandEncoderCopyTextureToBuffer(enc, &src, &dst, &ext);
            WGPUCommandBuffer cb = wgpuCommandEncoderFinish(enc, NULL);
            wgpuQueueSubmit(queue, 1, &cb);
            wgpuCommandBufferRelease(cb);
            wgpuCommandEncoderRelease(enc);
            int mapped = 0;
            wgpuBufferMapAsync(readback, WGPUMapMode_Read, 0, (size_t)ROW * H, (WGPUBufferMapCallbackInfo){
                .mode = WGPUCallbackMode_AllowProcessEvents, .callback = on_map, .userdata1 = &mapped });
            while (!mapped) wgpuDevicePoll(dev, true, NULL);
            if (mapped < 0) return 1;
            const uint8_t *src_px = wgpuBufferGetConstMappedRange(readback, 0, (size_t)ROW * H);
            for (int y = 0; y < H; y++) memcpy(frame + y * W * 4, src_px + y * ROW, W * 4);
            wgpuBufferUnmap(readback);
            ms[n] = now_ms() - start;
        }
        size_t lit = 0;
        for (size_t p = 0; p < (size_t)W * H; p++) lit += frame[p * 4 + 2] > 8;
        const char *name = mode == 0 ? "glow" : "sphere";
        qsort(ms, FRAMES, sizeof *ms, by_value);
        printf("%-6s %d points %dx%d, submit to CPU copy: p50 %.2f ms p95 %.2f ms, lit pixels %zu\n",
               name, POINTS, W, H, ms[FRAMES / 2], ms[FRAMES * 95 / 100], lit);
        char path[512];
        snprintf(path, sizeof path, "%s/%s.ppm", out, name);
        FILE *f = fopen(path, "wb");
        fprintf(f, "P6 %d %d 255\n", W, H);
        for (size_t p = 0; p < (size_t)W * H; p++) fwrite(frame + p * 4, 1, 3, f);
        fclose(f);
    }
    return 0;
}
