// The look of pkg/render (splat.blood, sphere.blood, lines.blood, tonemap.blood) in shaders. The
// integer arithmetic is deliberately the CPU's, so that the two images can be compared.

struct U {
    eye: vec4f,      // xyz, and the camera's distance to its target
    right: vec4f,
    up: vec4f,
    forward: vec4f,
    view: vec4f,     // width, height, focal length, world radius of a neuron
    limits: vec4i,   // glow radius floor and ceiling, disc scale in 1/256, min_px
    look: vec4i,     // style (0 sphere, 1 glow, 2 flat), shading in 1/256, dim in 1/256
}
@group(0) @binding(0) var<uniform> u: U;

const NEAR = 0.05;
const SPHERE_FROM = 3;
const MAX_RADIUS = 96.0;
const MAX_GLOW_RADIUS = 6;
const SUBPIXEL_MOST = 10;
const COVERED = 96.0;
const GLOW = 1;
const FLAT = 2;

struct Point { @location(0) pos: vec3f, @location(1) paint: vec4u }  // r, g, b, size class

struct Placed {
    seen: bool,
    quarter: vec2i,  // quarter pixels, measured from the centre of pixel 0
    depth: f32,
    radius: i32,     // before the class boost
    disc: bool,
}

fn to_camera(p: vec3f) -> vec3f {
    let d = p - u.eye.xyz;
    return vec3f(dot(d, u.right.xyz), dot(d, u.up.xyz), dot(d, u.forward.xyz));
}

fn to_screen(c: vec3f) -> vec2f {
    let scale = u.view.z / c.z;
    return vec2f(0.5 * u.view.x + c.x * scale, 0.5 * u.view.y - c.y * scale);
}

fn settled(base: i32) -> i32 {
    let glow = clamp(base, u.limits.x, u.limits.y);
    if u.look.x == GLOW { return min(glow, MAX_GLOW_RADIUS); }
    let min_px = u.limits.w;
    let wanted = max(base, min_px);
    if wanted < SPHERE_FROM { return min(glow, SPHERE_FROM - 1); }
    let least = select(0, min_px, min_px >= SPHERE_FROM);
    let radius = max((wanted * u.limits.z) >> 8u, least);
    if radius >= SPHERE_FROM { return radius; }
    return min(glow, SPHERE_FROM - 1);
}

fn place(pos: vec3f) -> Placed {
    var out: Placed;
    let c = to_camera(pos);
    if !(c.z >= NEAR) { return out; }
    out.seen = true;
    out.depth = c.z;
    out.quarter = vec2i(floor((to_screen(c) - 0.5) * 4.0 + 0.5));
    out.radius = settled(i32(clamp(u.view.w * u.view.z / c.z, 1.0, MAX_RADIUS)));
    out.disc = u.look.x != GLOW && out.radius >= SPHERE_FROM;
    return out;
}

fn corner(v: u32) -> vec2f {
    return vec2f(f32(v & 1u), f32(v >> 1u));
}

fn to_clip(pixel: vec2f, z: f32) -> vec4f {
    return vec4f(pixel.x / u.view.x * 2.0 - 1.0, 1.0 - pixel.y / u.view.y * 2.0, z, 1.0);
}

const CULLED = vec4f(2.0, 2.0, 0.0, 1.0);

struct Sprite {
    @builtin(position) at: vec4f,
    @location(0) @interpolate(flat) origin: vec2i,  // disc: top left pixel; glow: centre pixel
    @location(1) @interpolate(flat) offset: vec2f,  // of the centre within its pixel
    @location(2) @interpolate(flat) radius: i32,
    @location(3) @interpolate(flat) paint: vec3u,
    @location(4) @interpolate(flat) fade: u32,
}

fn fade_of(size: u32, depth: f32) -> u32 {
    if size != 0u || depth <= u.eye.w { return 256u; }
    let ratio = u.eye.w / depth;
    return u32(clamp(ratio * ratio, 0.3, 1.0) * 256.0);
}

@vertex fn disc_vs(@builtin(vertex_index) v: u32, point: Point) -> Sprite {
    var out: Sprite;
    out.at = CULLED;
    let p = place(point.pos);
    if !p.seen || !p.disc { return out; }
    let radius = p.radius + i32(min(point.paint.w, 2u));
    if radius > SUBPIXEL_MOST {
        out.origin = ((p.quarter + vec2i(2)) >> vec2u(2u)) - vec2i(radius);
    } else {
        out.origin = (p.quarter >> vec2u(2u)) - vec2i(radius);
        out.offset = vec2f(p.quarter & vec2i(3)) * 0.25;
    }
    out.radius = radius;
    out.paint = point.paint.xyz;
    out.fade = fade_of(point.paint.w, p.depth);
    // Reversed depth: the nearer centre is the larger value, and one disc has one depth.
    out.at = to_clip(vec2f(out.origin) + corner(v) * f32(2 * radius + 1), NEAR / p.depth);
    return out;
}

@fragment fn disc_fs(in: Sprite) -> @location(0) vec4f {
    let tap = vec2i(floor(in.at.xy)) - in.origin;
    let d = vec2f(tap - vec2i(in.radius)) - in.offset;
    let r = f32(in.radius);
    let coverage = round(255.0 * clamp(r - length(d) + 0.5, 0.0, 1.0));
    if coverage < COVERED { discard; }
    let n = vec2f(d.x, -d.y) / r;
    let nz = sqrt(max(1.0 - dot(n, n), 0.0));
    let lambert = max(-0.45 * n.x + 0.6 * n.y + 0.66 * nz, 0.0);
    let diffuse = (0.3 + 0.7 * lambert) * (0.5 + 0.5 * nz);
    let facing = max(-0.247 * n.x + 0.329 * n.y + 0.911 * nz, 0.0);
    let f4 = facing * facing * facing * facing;
    let f8 = f4 * f4;
    let highlight = 0.55 * f8 * f8 * f8;
    let strength = u32(u.look.y);
    let diffuse8 = 255u - ((strength * (255u - u32(round(255.0 * min(diffuse, 1.0))))) >> 8u);
    let highlight8 = (strength * u32(round(255.0 * highlight))) >> 8u;
    let lit = min((in.paint * diffuse8) / vec3u(255u) + vec3u(highlight8), vec3u(255u));
    let value = (((lit * in.fade) >> vec3u(8u)) * u32(coverage)) / vec3u(255u);
    return vec4f(vec3f(value) / 255.0, 1.0);
}

// Glow sums are in units of 1/255, so one full hit is 1.
@vertex fn glow_vs(@builtin(vertex_index) v: u32, point: Point) -> Sprite {
    var out: Sprite;
    out.at = CULLED;
    let p = place(point.pos);
    if !p.seen || p.disc { return out; }
    let radius = p.radius + i32(min(point.paint.w, 2u));
    out.origin = p.quarter >> vec2u(2u);
    out.offset = vec2f(p.quarter & vec2i(3)) * 0.25;
    out.radius = radius;
    let fade = fade_of(point.paint.w, p.depth);
    let scale = select(256u, (u32(u.look.z) * fade) >> 8u, point.paint.w == 0u);
    out.paint = (point.paint.xyz * scale) >> vec3u(8u);
    out.at = to_clip(vec2f(out.origin - vec2i(radius)) + corner(v) * f32(2 * radius + 1), 0.0);
    return out;
}

@fragment fn glow_fs(in: Sprite) -> @location(0) vec4f {
    let d = vec2f(vec2i(floor(in.at.xy)) - in.origin) - in.offset;
    let sigma = f32(in.radius) * 0.5 + 0.4;
    let weight = u32(round(255.0 * exp(-dot(d, d) / (2.0 * sigma * sigma))));
    let value = (in.paint * weight + vec3u(127u)) / vec3u(255u);
    return vec4f(vec3f(value) / 255.0, 0.0);
}

// A link, already projected: endpoints in pixels, both in front of the near plane.
struct Segment { @location(0) a: vec2f, @location(1) b: vec2f, @location(2) paint: vec4u }

struct Wu {
    @builtin(position) at: vec4f,
    @location(0) @interpolate(flat) start: vec2f,  // (major, minor) from the centre of pixel 0
    @location(1) @interpolate(flat) slope: f32,
    @location(2) @interpolate(flat) span: vec2f,  // first and last pixel along the major axis
    @location(3) @interpolate(flat) steep: u32,
    @location(4) @interpolate(flat) paint: vec3u,
}

@vertex fn line_vs(@builtin(vertex_index) v: u32, line: Segment) -> Wu {
    var out: Wu;
    let steep = abs(line.b.y - line.a.y) > abs(line.b.x - line.a.x);
    var a = line.a - 0.5;
    var b = line.b - 0.5;
    if steep { a = a.yx; b = b.yx; }
    let run = b.x - a.x;
    out.start = a;
    out.slope = select((b.y - a.y) / run, 0.0, run == 0.0);
    out.span = floor(vec2f(min(a.x, b.x), max(a.x, b.x)) + 0.5);
    out.steep = u32(steep);
    out.paint = line.paint.xyz;
    let major = select(out.span.x, out.span.y + 1.0, (v & 1u) == 1u);
    // Pixel centres sit at +0.5 of their index; two rows either side cover both Wu pixels.
    let minor = a.y + out.slope * (major - 0.5 - a.x) + 0.5 + select(-2.0, 2.0, v >= 2u);
    var pixel = vec2f(major, minor);
    if steep { pixel = pixel.yx; }
    out.at = to_clip(pixel, 0.0);
    return out;
}

@fragment fn line_fs(in: Wu) -> @location(0) vec4f {
    var px = floor(in.at.xy);
    if in.steep == 1u { px = px.yx; }
    if px.x < in.span.x || px.x > in.span.y { discard; }
    let minor = in.start.y + in.slope * (px.x - in.start.x);
    let pixel = floor(minor);
    let far = u32((minor - pixel) * 256.0);
    var weight = 0u;
    if px.y == pixel { weight = 256u - far; }
    if px.y == pixel + 1.0 { weight = far; }
    return vec4f(vec3f((in.paint * weight) >> vec3u(8u)) / 255.0, 0.0);
}

// A block drawn as its image: `draw_quad` of pkg/render/lod.blood.
struct Quad {
    @location(0) rect: vec4f,    // left, top, right, bottom in pixels
    @location(1) gain: vec4f,
    @location(2) plane: vec4f,   // x of the plane, y0, z0
    @location(3) texel: vec2f,   // world size along y and along z
    @location(4) level: vec2u,   // texels across, and where they start
}

struct Image {
    @builtin(position) at: vec4f,
    @location(0) @interpolate(flat) gain: vec4f,
    @location(1) @interpolate(flat) plane: vec3f,
    @location(2) @interpolate(flat) texel: vec2f,
    @location(3) @interpolate(flat) level: vec2u,
}

// Colour sums, with a ring of empty texels round each level.
@group(1) @binding(0) var<storage, read> texels: array<vec4f>;

@vertex fn image_vs(@builtin(vertex_index) v: u32, quad: Quad) -> Image {
    var out: Image;
    out.at = to_clip(mix(quad.rect.xy, quad.rect.zw, corner(v)), 0.0);
    out.gain = quad.gain;
    out.plane = quad.plane.xyz;
    out.texel = quad.texel;
    out.level = quad.level;
    return out;
}

@fragment fn image_fs(in: Image) -> @location(0) vec4f {
    let across = in.at.x - 0.5 * u.view.x;
    let down = 0.5 * u.view.y - in.at.y;
    let ray = u.forward.xyz * u.view.z + u.right.xyz * across + u.up.xyz * down;
    let t = (in.plane.x - u.eye.x) / ray.x;
    if !(t > 0.0) { discard; }
    // 0 is the centre of the ring's first texel and 1 that of the first texel inside it.
    let tc = (u.eye.z + t * ray.z - in.plane.z) / in.texel.y + 0.5;
    let tr = (u.eye.y + t * ray.y - in.plane.y) / in.texel.x + 0.5;
    let reach = f32(in.level.x) + 1.0;
    if !(tc >= 0.0 && tc < reach && tr >= 0.0 && tr < reach) { discard; }
    let column = u32(tc);
    let row = u32(tr);
    let fx = tc - f32(column);
    let fy = tr - f32(row);
    let stride = in.level.x + 2u;
    let a = in.level.y + row * stride + column;
    let b = a + stride;
    let sum = texels[a] * ((1.0 - fx) * (1.0 - fy)) + texels[a + 1u] * (fx * (1.0 - fy))
        + texels[b] * ((1.0 - fx) * fy) + texels[b + 1u] * (fx * fy);
    let depth = t * u.view.z;
    let ratio = u.eye.w / depth;
    let fade = select(clamp(ratio * ratio, 0.3, 1.0), 1.0, depth <= u.eye.w);
    let area = u.view.z / (in.texel.x * in.texel.y);
    let light = t * t * area / abs(ray.x) * fade;
    let value = min(floor(sum * in.gain * light + 0.5), vec4f(65535.0));
    return vec4f(value.rgb / 255.0, 0.0);
}

@group(0) @binding(0) var glow_sum: texture_2d<f32>;
@group(0) @binding(1) var discs: texture_2d<f32>;

@vertex fn full_vs(@builtin(vertex_index) v: u32) -> @builtin(position) vec4f {
    return vec4f(f32((v << 1u) & 2u) * 2.0 - 1.0, f32(v & 2u) * 2.0 - 1.0, 0.0, 1.0);
}

// Spheres go over the tonemapped glow and lines, and lines stay where they are brighter.
@fragment fn tone_fs(@builtin(position) p: vec4f) -> @location(0) vec4f {
    let lit = 1.0 - exp(-1.53 * textureLoad(glow_sum, vec2i(p.xy), 0).rgb);
    return vec4f(max(lit, textureLoad(discs, vec2i(p.xy), 0).rgb), 1.0);
}
