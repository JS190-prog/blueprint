#version 330
// Procedural aerial landscape: raymarched heightfield terrain, heightfield trees,
// water with reflection/refraction/surf, a cloud layer, height fog and filmic post.
// Every uniform below is listed with its default in scripts/render.py (DEFAULTS).
// Units are metres; y is up.

out vec4 fragColor;

uniform vec2  uRes;
uniform vec2  uJitter;        // sub-pixel offset for supersampling (pixels)
uniform float uTime;          // seconds since the shot started
uniform vec3  uCamPos;
uniform vec3  uCamTarget;
uniform float uFov;           // vertical field of view, degrees
uniform float uRoll;          // degrees
uniform float uQuality;       // 0 = preview, 1 = final
uniform vec4  uProbe;         // x, z, span, mode (mode 1 = write ground height instead of colour)

// terrain
uniform float uSeed;
uniform float uTerrainScale;  // horizontal feature size (m)
uniform float uTerrainHeight; // fbm amplitude (m)
uniform float uTerrainOffset;
uniform vec2  uTilt;          // plane slope added to the terrain (dh/dx, dh/dz)
uniform vec4  uPeak;          // x, z, height, radius   (height 0 = off)
uniform vec4  uBasin;         // x, z, depth, radius    (depth 0 = off)
uniform vec4  uRiver;         // amplitude, wavelength, width, depth below water (width 0 = off)
uniform float uRiverX;        // x of the river's centre line (river runs along z)

// surface materials
uniform float uSnowLine;
uniform float uSnow;          // snow amount on ground and trees, 0..1
uniform vec3  uGrass;
uniform vec3  uGrass2;
uniform vec3  uRock;
uniform vec3  uSand;
uniform float uSandWidth;     // height band above the water that stays sand (m)

// trees
uniform float uTreeDensity;   // 0..1
uniform float uTreeSize;      // cell size (m)
uniform float uTreeHeight;    // (m)
uniform float uTreeType;      // 0 conifer, 1 broadleaf, 2 palm
uniform float uTreeLine;      // no trees above this height
uniform float uTreeClump;     // 0 even cover .. 1 patchy with clearings
uniform vec3  uTreeColor;
uniform vec3  uTreeColor2;

// water
uniform float uWaterLevel;
uniform vec3  uWaterShallow;
uniform vec3  uWaterDeep;
uniform float uWaterClarity;  // metres of visibility
uniform float uWaterRough;    // ripple strength
uniform float uSurf;          // breaking waves toward the shore, 0..1
uniform float uIce;           // 0..1 frosted / frozen look

// light, sky, atmosphere
uniform vec3  uSunDir;
uniform vec3  uSunColor;
uniform vec3  uSkyZenith;
uniform vec3  uSkyHorizon;
uniform float uFogDensity;
uniform float uFogFalloff;
uniform vec3  uFogColor;
uniform float uCloudCover;    // 0..1
uniform float uCloudHeight;
uniform float uCloudScale;
uniform vec2  uCloudWind;     // m/s

// post
uniform float uExposure;
uniform float uSaturation;
uniform float uContrast;
uniform float uVignette;

const mat2 M2 = mat2(0.8, -0.6, 0.6, 0.8);
vec3 SUN;

// ---------------------------------------------------------------- noise
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}
// value noise in [-1,1] with analytic derivatives (x = value, yz = d/dx, d/dy)
vec3 noised(vec2 x) {
    vec2 p = floor(x), f = fract(x);
    vec2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    vec2 du = 30.0 * f * f * (f * (f - 2.0) + 1.0);
    float a = hash12(p), b = hash12(p + vec2(1, 0));
    float c = hash12(p + vec2(0, 1)), d = hash12(p + vec2(1, 1));
    float k1 = b - a, k2 = c - a, k4 = a - b - c + d;
    return vec3(-1.0 + 2.0 * (a + k1 * u.x + k2 * u.y + k4 * u.x * u.y),
                2.0 * du * vec2(k1 + k4 * u.y, k2 + k4 * u.x));
}
float noise(vec2 x) {
    vec2 p = floor(x), f = fract(x);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash12(p), b = hash12(p + vec2(1, 0));
    float c = hash12(p + vec2(0, 1)), d = hash12(p + vec2(1, 1));
    return -1.0 + 2.0 * mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}
float fbm(vec2 p, int oct) {
    float a = 0.0, b = 0.5;
    for (int i = 0; i < oct; i++) { a += b * noise(p); b *= 0.5; p = M2 * p * 2.03; }
    return a;
}

// ---------------------------------------------------------------- terrain
float maxHeight(vec2 xz) {
    return uTerrainOffset + uTerrainHeight * 1.4 + abs(uPeak.z) * 1.6 + dot(xz, uTilt) + uTreeHeight * 1.5;
}

// x = height, yz = smooth gradient (low octaves only; used for masks, not for shading)
vec3 terrain(vec2 xz, int oct) {
    vec2 p = xz / uTerrainScale + uSeed * vec2(17.31, -9.17);
    float a = 0.0, b = 1.0;
    vec2 d = vec2(0.0), g = vec2(0.0);
    mat2 J = mat2(1.0);
    for (int i = 0; i < oct; i++) {
        vec3 n = noised(p);
        d += n.yz;
        float w = 1.0 / (1.0 + dot(d, d));      // erosion-like damping on slopes
        a += b * n.x * w;
        if (i < 5) g += b * (transpose(J) * n.yz) * w;
        b *= 0.5; p = M2 * p * 2.0; J = 2.0 * M2 * J;
    }
    float h = a * uTerrainHeight + uTerrainOffset + dot(xz, uTilt);
    g = g * uTerrainHeight / uTerrainScale + uTilt;

    if (uPeak.z != 0.0) {
        vec2 dp = xz - uPeak.xy;
        float R2 = uPeak.w * uPeak.w;
        float e = exp(-dot(dp, dp) / R2);
        vec2 q = xz / (uPeak.w * 0.45) + 5.1;
        float rid = 0.0, bb = 0.5;
        for (int i = 0; i < 4; i++) { rid += bb * (1.0 - abs(noise(q))); bb *= 0.38; q = M2 * q * 2.1; }
        float pk = uPeak.z * pow(e, 0.85) * (0.55 + 0.75 * rid);
        h += pk;
        g += pk * (-2.0 * dp / R2);
    }
    if (uBasin.z != 0.0) {
        vec2 dp = xz - uBasin.xy;
        float R2 = uBasin.w * uBasin.w;
        float e = exp(-dot(dp, dp) / R2);
        h -= uBasin.z * e;
        g -= uBasin.z * e * (-2.0 * dp / R2);
    }
    if (uRiver.z > 0.0) {
        float cx = uRiverX + uRiver.x * sin(xz.y / uRiver.y) + 0.4 * uRiver.x * sin(xz.y / (uRiver.y * 0.37) + 1.3);
        float dist = abs(xz.x - cx);
        float k = smoothstep(uRiver.z * 0.5, uRiver.z * 0.5 + uRiver.z * 3.0, dist);
        float bed = uWaterLevel - uRiver.w
                  + uRiver.w * 1.6 * max(noise(xz * 0.12 + 7.0), 0.0) * smoothstep(0.2, 0.8, noise(xz * 0.02));
        h = mix(min(h, bed), h, k);
        g *= k;
    }
    return vec3(h, g);
}

// ---------------------------------------------------------------- trees
float treeMask(vec2 xz, vec3 ter) {
    float m = uTreeDensity;
    m *= smoothstep(uWaterLevel + uSandWidth, uWaterLevel + uSandWidth + 3.0, ter.x);
    m *= 1.0 - smoothstep(uTreeLine - 80.0, uTreeLine, ter.x + 40.0 * noise(xz * 0.01));
    m *= 1.0 - smoothstep(0.55, 0.95, length(ter.yz));
    float cl = 0.5 + 0.5 * fbm(xz / (uTreeSize * 30.0) + 3.7, 3) * 1.6;
    m *= mix(1.0, smoothstep(0.35, 0.6, cl), uTreeClump);
    return m;
}

float treeFade(float t) {
    float far = mix(1200.0, 3500.0, uQuality);
    return 1.0 - smoothstep(far * 0.55, far, t);
}

float sdEllipsoid(vec3 p, vec3 r) {
    float k0 = length(p / r), k1 = length(p / (r * r));
    return k0 * (k0 - 1.0) / k1;
}

// Signed distance to the trees around p. yl = height of p above the local ground.
// Returns x = distance, y = per-tree random, z = 0..1 height within the tree, w = 1 on the trunk.
vec4 treeSDF(vec3 p, float yl, float mask, float fade) {
    vec4 res = vec4(1e5, 0.0, 0.0, 0.0);
    vec2 cell = p.xz / uTreeSize;
    vec2 ic = floor(cell), fc = fract(cell);
    for (int j = -1; j <= 1; j++)
    for (int i = -1; i <= 1; i++) {
        vec2 o = vec2(i, j);
        float hh = hash12(ic + o + 71.3);
        if (hh > mask) continue;
        vec2 c = o + 0.15 + 0.7 * hash22(ic + o);
        float sz = (0.65 + 0.7 * hash12(ic + o + 13.1)) * fade;   // distant trees shrink into the ground
        float R = uTreeSize * 0.5 * sz;
        float H = uTreeHeight * sz;
        vec3 q = vec3((fc.x - c.x) * uTreeSize, yl, (fc.y - c.y) * uTreeSize);
        float ang = atan(q.z, q.x);
        float d, part = 0.0;
        if (uTreeType < 0.5) {                 // conifer: ragged cone with branch whorls
            float r = length(q.xz) * (1.0 + 0.15 * sin(ang * 7.0 + hh * 40.0) + 0.07 * sin(ang * 13.0 + hh * 9.0));
            float y = clamp(q.y / H, 0.0, 1.0);
            float whorl = 0.5 + 0.5 * sin(q.y / H * 26.0 + hh * 6.0);
            d = (r - R * (1.0 - y) * (0.8 + 0.25 * whorl)) * 0.7;
            d = max(d, max(0.12 * H - q.y, q.y - H));
            float tr = max(length(q.xz) - 0.18 * sz - 0.05, q.y - 0.2 * H);
            if (tr < d) { d = tr; part = 1.0; }
        } else if (uTreeType < 1.5) {          // broadleaf: lumpy ellipsoid crown on a trunk
            vec3 e = q - vec3(0.0, H * 0.62, 0.0);
            d = sdEllipsoid(e, vec3(R, H * 0.4, R) * 1.05);
            d += R * 0.12 * sin(e.x * 1.3 + hh * 9.0) * sin(e.y * 1.5 + hh * 3.0) * sin(e.z * 1.4);
            d *= 0.8;
            float tr = max(length(q.xz) - 0.2 * sz - 0.05, q.y - 0.45 * H);
            if (tr < d) { d = tr; part = 1.0; }
        } else {                               // palm: leaning trunk + star of drooping fronds
            vec2 lean = vec2(cos(hh * 40.0), sin(hh * 40.0)) * R * 0.5;
            float y = clamp(q.y / H, 0.0, 1.0);
            vec3 qt = q; qt.xz -= lean * y * y;
            float tr = max(length(qt.xz) - 0.2 * sz - 0.06, q.y - H);
            vec3 qc = q; qc.xz -= lean;
            float r = length(qc.xz);
            float star = pow(abs(cos(atan(qc.z, qc.x) * 3.5 + hh * 6.28)), 2.0);
            float L = R * 1.6 * (0.35 + 0.65 * star);
            float yt = H - 0.45 * r * r / R;
            float thick = 0.45 * sz * (1.0 - clamp(r / L, 0.0, 1.0)) + 0.05;
            d = max(abs(q.y - yt) * 0.6 - thick, r - L);
            if (tr < d) { d = tr; part = 1.0; }
        }
        if (d < res.x) res = vec4(d, hh, clamp(q.y / H, 0.0, 1.0), part);
    }
    return res;
}

// Distance estimate to ground + trees. fadeT = camera distance used for tree LOD.
// tr = nearest tree (x = 1e5 when none), ground = terrain height under p.
float sceneDist(vec3 p, float fadeT, int oct, out vec4 tr, out float ground) {
    vec3 ter = terrain(p.xz, oct);
    ground = ter.x;
    float dy = p.y - ground;
    float d = dy * 0.5;
    tr = vec4(1e5, 0.0, 0.0, 0.0);
    if (uTreeDensity > 0.0 && dy < uTreeHeight * 1.5 + 2.0) {
        float f = treeFade(fadeT);
        float m = f > 0.0 ? treeMask(p.xz, ter) : 0.0;
        if (m > 0.0) {
            tr = treeSDF(p, dy, m, f);
            d = min(min(d, tr.x), uTreeSize * 0.4);   // never step past the 3x3 cell neighbourhood
        }
    }
    return d;
}

int octFor(float t) {
    float q = mix(0.6, 1.0, uQuality);
    return int(clamp(q * (13.0 - log2(1.0 + t / 150.0) * 1.6), 4.0, 12.0));
}

// returns hit distance or -1
float march(vec3 ro, vec3 rd, float tmax, int steps) {
    float t = 1.0, tPrev = 0.0;
    vec4 tr; float g;
    for (int i = 0; i < steps; i++) {
        vec3 p = ro + rd * t;
        if (t > tmax || (rd.y > 0.0 && p.y > maxHeight(p.xz))) return -1.0;
        float d = sceneDist(p, t, octFor(t), tr, g);
        if (d < 0.0) {
            for (int k = 0; k < 6; k++) {       // bisect the overshoot
                float tm = 0.5 * (tPrev + t);
                if (sceneDist(ro + rd * tm, tm, octFor(tm), tr, g) < 0.0) t = tm; else tPrev = tm;
            }
            return t;
        }
        if (d < 0.0004 * t + 0.005) return t;
        tPrev = t;
        t += max(d, 0.0008 * t);
    }
    return -1.0;
}

float softShadow(vec3 ro, vec3 rd, float camT) {
    float res = 1.0, t = 0.3;
    int n = uQuality > 0.5 ? 72 : 32;
    vec4 tr; float g;
    for (int i = 0; i < n; i++) {
        vec3 p = ro + rd * t;
        if (p.y > maxHeight(p.xz)) break;
        float d = sceneDist(p, camT, 7, tr, g);
        res = min(res, 8.0 * d / t);
        if (res < 0.001) break;
        t += clamp(d, 0.15 + 0.01 * t, 200.0);
    }
    return smoothstep(0.0, 1.0, res);
}

vec3 terrainNormal(vec2 xz, float t) {
    float e = 0.02 + 0.0015 * t;
    int oct = octFor(t) + 2;
    float hx = terrain(xz + vec2(e, 0), oct).x - terrain(xz - vec2(e, 0), oct).x;
    float hz = terrain(xz + vec2(0, e), oct).x - terrain(xz - vec2(0, e), oct).x;
    return normalize(vec3(-hx, 2.0 * e, -hz));
}

float treeOnly(vec3 p, float mask, float fade) {
    return treeSDF(p, p.y - terrain(p.xz, 7).x, mask, fade).x;
}

vec3 treeNormal(vec3 p, float t, float mask, float fade) {
    vec2 k = vec2(1.0, -1.0);
    float e = 0.03 + 0.0004 * t;
    return normalize(k.xyy * treeOnly(p + k.xyy * e, mask, fade) + k.yyx * treeOnly(p + k.yyx * e, mask, fade)
                   + k.yxy * treeOnly(p + k.yxy * e, mask, fade) + k.xxx * treeOnly(p + k.xxx * e, mask, fade));
}

// ---------------------------------------------------------------- sky & clouds
vec3 sky(vec3 rd) {
    float y = max(rd.y, 0.0);
    vec3 col = mix(uSkyHorizon, uSkyZenith, pow(y, 0.5));
    float sd = max(dot(rd, SUN), 0.0);
    col += uSunColor * (0.18 * pow(sd, 5.0) + 0.35 * pow(sd, 60.0));
    col += uSunColor * 30.0 * smoothstep(0.99955, 0.9998, sd);
    if (rd.y < 0.0) col = mix(col, uFogColor, clamp(-rd.y * 4.0, 0.0, 1.0));
    return col;
}

float cloudDensity(vec2 xz) {
    vec2 q = (xz + uCloudWind * uTime) / uCloudScale;
    float n = 0.5 + 0.5 * fbm(q, 6) * 1.4;
    return smoothstep(1.0 - uCloudCover, 1.0 - uCloudCover + 0.3, n);
}

// rgb = colour, a = coverage, for the cloud plane along the ray (tmax = scene hit distance)
vec4 clouds(vec3 ro, vec3 rd, float tmax) {
    if (uCloudCover <= 0.0 || abs(rd.y) < 1e-4) return vec4(0.0);
    float t = (uCloudHeight - ro.y) / rd.y;
    if (t < 0.0 || t > tmax) return vec4(0.0);
    vec3 p = ro + rd * t;
    float d = cloudDensity(p.xz);
    if (d <= 0.0) return vec4(0.0);
    float d2 = cloudDensity(p.xz + SUN.xz / max(SUN.y, 0.1) * uCloudScale * 0.06);
    float lit = exp(-2.2 * d2);
    float below = step(ro.y, uCloudHeight);         // seen from underneath: darker bellies
    vec3 base = mix(uSkyHorizon * 0.9, uSkyZenith * 0.55 + uFogColor * 0.3, below);
    vec3 col = mix(base, uSunColor * 1.1 + 0.25, lit * mix(1.0, 0.55, below));
    col += uSunColor * 0.6 * pow(max(dot(rd, SUN), 0.0), 8.0) * (1.0 - d);  // silver lining
    float fade = 1.0 - smoothstep(uCloudScale * 6.0, uCloudScale * 18.0, t);
    float a = d * fade;
    float fog = 1.0 - exp(-t * uFogDensity * 0.3);
    col = mix(col, sky(rd), fog);
    return vec4(col, a);
}

float cloudShadow(vec3 p) {
    if (uCloudCover <= 0.0) return 1.0;
    vec3 c = p + SUN * max(uCloudHeight - p.y, 0.0) / max(SUN.y, 0.05);
    return 1.0 - 0.65 * cloudDensity(c.xz);
}

// ---------------------------------------------------------------- shading
vec3 groundAlbedo(vec3 p, vec3 n, float mask, float fade) {
    float slope = 1.0 - n.y;
    float v = fbm(p.xz * 0.02, 4);
    vec3 grass = mix(uGrass, uGrass2, smoothstep(-0.3, 0.4, v + 0.3 * noise(p.xz * 0.2)));
    vec3 rock = uRock * (0.8 + 0.15 * noise(vec2(p.y * 0.05, p.x * 0.004)) + 0.25 * noise(p.xz * 0.3)
                          + 0.15 * fbm(p.xz * 0.08 + p.y * 0.03, 3));
    vec3 col = mix(grass, rock, smoothstep(0.25, 0.45, slope + 0.1 * v));
    // forest floor near the camera; beyond tree LOD the ground takes the canopy colour
    col = mix(col, mix(col * 0.55, mix(uTreeColor, uTreeColor2, 0.5) * 0.8, 1.0 - fade), mask * 0.85);
    float sand = 1.0 - smoothstep(uWaterLevel + uSandWidth, uWaterLevel + uSandWidth + 3.0, p.y + 1.5 * v);
    col = mix(col, uSand * (0.9 + 0.2 * noise(p.xz * 0.5)), sand * (1.0 - smoothstep(0.25, 0.5, slope)));
    float alt = smoothstep(uSnowLine - 60.0, uSnowLine + 60.0, p.y + 120.0 * v);
    float snow = max(alt, uSnow);
    float lo = mix(0.5, 0.25, smoothstep(uSnowLine, uSnowLine + 500.0, p.y));   // high faces hold more snow
    snow *= smoothstep(lo, lo + 0.25, n.y + 0.2 * v + 0.15 * noise(p.xz * 0.15));
    return mix(col, vec3(0.92, 0.94, 0.98), snow);
}

vec3 treeAlbedo(vec3 p, vec3 n, float id, float rel) {
    vec3 col = mix(uTreeColor, uTreeColor2, id * id);
    col *= 0.75 + 0.5 * noise(p.xz * 1.3);
    col *= 0.45 + 0.55 * rel;                                       // darker low in the crown
    float snow = uSnow * smoothstep(0.2, 0.6, n.y + 0.35 * noise(p.xz * 3.0) + 0.25 * rel);
    return mix(col, vec3(0.9, 0.93, 0.97), snow);
}

vec3 light(vec3 p, vec3 n, vec3 alb, float ao, bool shadow, float spec, vec3 rd, float camT) {
    float dif = clamp(dot(n, SUN), 0.0, 1.0);
    float sh = 1.0;
    if (shadow && dif > 0.0) sh = softShadow(p + n * 0.15, SUN, camT);
    sh *= cloudShadow(p);
    vec3 skyAmb = mix(uFogColor, uSkyZenith, 0.5 + 0.5 * n.y) * (0.5 + 0.5 * n.y);
    skyAmb = mix(vec3(dot(skyAmb, vec3(0.333))), skyAmb, 0.6);      // keep shadows from turning cyan
    float bounce = clamp(-n.y * 0.5 + 0.5, 0.0, 1.0) * 0.15;
    vec3 col = alb * (uSunColor * dif * sh * 1.8 + skyAmb * 0.75 * ao + uSunColor * bounce * ao * 0.3);
    if (spec > 0.0) {
        vec3 h = normalize(SUN - rd);
        col += uSunColor * spec * pow(clamp(dot(n, h), 0.0, 1.0), 40.0) * sh;
    }
    return col;
}

vec3 shadeHit(vec3 ro, vec3 rd, float t, bool shadow) {
    vec3 p = ro + rd * t;
    vec4 tr; float g;
    sceneDist(p, t, octFor(t) + 2, tr, g);
    vec3 ter = terrain(p.xz, 6);
    float fade = treeFade(t);
    float mask = uTreeDensity > 0.0 ? treeMask(p.xz, ter) : 0.0;
    bool isTree = tr.x < 1e4 && tr.x < (p.y - g) * 0.5;
    vec3 n, alb;
    float ao, spec;
    if (isTree) {
        n = treeNormal(p, t, mask, fade);
        alb = tr.w > 0.5 ? vec3(0.13, 0.10, 0.08) : treeAlbedo(p, n, tr.y, tr.z);
        ao = 0.3 + 0.7 * tr.z;
        spec = 0.02;
    } else {
        n = terrainNormal(p.xz, t);
        alb = groundAlbedo(p, n, mask, fade);
        ao = 1.0 - 0.45 * mask * fade;
        spec = uSnow * 0.15;
    }
    return light(p, n, alb, ao, shadow, spec, rd, t);
}

vec3 applyFog(vec3 col, vec3 ro, vec3 rd, float t) {
    float b = uFogFalloff;
    float ry = abs(rd.y) < 1e-4 ? 1e-4 : rd.y;
    float amount = uFogDensity * exp(-ro.y * b) * (1.0 - exp(-t * ry * b)) / (ry * b);
    amount = 1.0 - exp(-max(amount, 0.0));
    vec3 fc = mix(uFogColor, uSunColor * 0.9 + uFogColor * 0.3, pow(max(dot(rd, SUN), 0.0), 6.0));
    return mix(col, fc, amount);
}

vec3 waterNormal(vec2 xz, float t, float depth) {
    float fade = 1.0 - smoothstep(200.0, 3000.0, t);
    vec2 p = xz * 0.07;
    vec2 g = noised(p + uTime * vec2(0.03, 0.05)).yz * 0.5
           + noised(p * 2.7 - uTime * vec2(0.06, 0.02)).yz * 0.25
           + noised(p * 7.3 + uTime * vec2(0.02, -0.08)).yz * 0.12 * fade;
    g *= uWaterRough;
    if (uSurf > 0.0) {                       // swell travelling toward the shore along isobaths
        float ph = depth * 0.55 - uTime * 1.6 + 2.0 * noise(xz * 0.01);
        g += uSurf * 0.2 * cos(ph) * fade * smoothstep(25.0, 2.0, depth);
    }
    g *= mix(1.0, 0.3, smoothstep(0.0, 4000.0, t));
    return normalize(vec3(-g.x, 1.0, -g.y));
}

vec3 shadeWater(vec3 ro, vec3 rd, float t) {
    vec3 p = ro + rd * t;
    vec3 ter = terrain(p.xz, 7);
    float depth = max(uWaterLevel - ter.x, 0.0);
    vec3 n = waterNormal(p.xz, t, depth);

    // refraction: lit sea bed seen through the water column
    vec3 bedP = vec3(p.x, ter.x, p.z);
    vec3 bedN = normalize(vec3(-ter.y, 1.0, -ter.z));
    vec3 bed = groundAlbedo(bedP, bedN, 0.0, 1.0);
    float caustic = 1.0 + 0.5 * uSurf * pow(0.5 + 0.5 * noise(p.xz * 0.35 + uTime * 0.4), 3.0);
    bed = bed * uWaterShallow * (clamp(dot(bedN, SUN), 0.0, 1.0) * 1.6 * cloudShadow(bedP) * caustic + 0.35);
    float path = depth * (1.0 + 0.6 / max(-rd.y, 0.15));
    vec3 trans = exp(-path / max(uWaterClarity, 0.1) * vec3(1.6, 0.75, 0.55));
    vec3 refr = bed * trans + uWaterDeep * (1.0 - trans) * (0.5 + 0.5 * clamp(SUN.y * 2.0, 0.2, 1.0));

    // reflection of terrain, trees and sky
    vec3 rr = reflect(rd, n);
    rr.y = abs(rr.y);
    vec3 refl;
    int steps = uQuality > 0.5 ? 160 : 70;
    float tr = march(p + vec3(0, 0.3, 0), rr, 12000.0, steps);
    if (tr > 0.0) {
        refl = shadeHit(p + vec3(0, 0.3, 0), rr, tr, false);
        refl = applyFog(refl, p, rr, tr);
    } else {
        refl = sky(rr);
        vec4 cl = clouds(p, rr, 1e9);
        refl = mix(refl, cl.rgb, cl.a);
    }
    float fres = 0.02 + 0.98 * pow(1.0 - clamp(dot(-rd, n), 0.0, 1.0), 5.0);
    fres = mix(fres, 0.05, uIce);
    vec3 col = mix(refr, refl, fres);
    col += uSunColor * 1.5 * pow(clamp(dot(reflect(rd, n), SUN), 0.0, 1.0), 600.0) * cloudShadow(p) * (1.0 - uIce);

    // foam: shoreline lace + breaking crests
    float lace = 1.0 - smoothstep(0.0, 0.8 + 1.2 * uSurf, depth + 0.6 * noise(p.xz * 0.6 + uTime * 0.3));
    float crest = 0.0;
    if (uSurf > 0.0) {
        float ph = depth * 0.55 - uTime * 1.6 + 2.0 * noise(p.xz * 0.01);
        float band = smoothstep(0.75, 0.98, sin(ph));
        float breakZone = smoothstep(14.0, 4.0, depth) * smoothstep(0.0, 1.5, depth);
        crest = band * breakZone * (0.55 + 0.45 * noise(p.xz * 0.25 + uTime * 0.5));
        crest += smoothstep(5.0, 0.5, depth) * 0.6 * (0.5 + 0.5 * noise(p.xz * 0.4 - uTime * 0.6));
    }
    float foam = clamp(max(lace * 0.85, crest) * (0.6 + 0.4 * noise(p.xz * 1.7 + uTime)), 0.0, 1.0);
    vec3 foamCol = vec3(0.95) * (uSunColor * clamp(SUN.y + 0.2, 0.0, 1.0) * 1.3 + uSkyZenith * 0.5);
    col = mix(col, foamCol, foam);
    vec3 ice = vec3(0.75, 0.82, 0.86) * (uSunColor * 0.9 + uSkyZenith * 0.4);
    col = mix(col, mix(col, ice, 0.35), uIce);
    return col;
}

// ---------------------------------------------------------------- post
vec3 aces(vec3 x) {
    return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}

void main() {
    SUN = normalize(uSunDir);
    if (uProbe.w > 0.5) {                     // height probe for camera placement (render.py --probe)
        vec2 xz = uProbe.xy + (gl_FragCoord.xy / uRes - 0.5) * uProbe.z;
        fragColor = vec4(terrain(xz, 12).x, 0.0, 0.0, 1.0);
        return;
    }
    vec2 frag = gl_FragCoord.xy + uJitter;
    vec2 uv = (2.0 * frag - uRes) / uRes.y;

    vec3 ro = uCamPos;
    vec3 fw = normalize(uCamTarget - ro);
    vec3 upRef = abs(fw.y) > 0.999 ? vec3(0, 0, 1) : vec3(0, 1, 0);
    vec3 rt = normalize(cross(fw, upRef));
    vec3 up = cross(rt, fw);
    float rl = radians(uRoll);
    vec3 rt2 = rt * cos(rl) + up * sin(rl);
    vec3 up2 = up * cos(rl) - rt * sin(rl);
    float f = 1.0 / tan(radians(uFov) * 0.5);
    vec3 rd = normalize(uv.x * rt2 + uv.y * up2 + f * fw);

    float tmax = 30000.0;
    int steps = uQuality > 0.5 ? 400 : 180;
    float t = march(ro, rd, tmax, steps);
    float tw = (rd.y < 0.0 && ro.y > uWaterLevel) ? (uWaterLevel - ro.y) / rd.y : -1.0;

    vec3 col;
    float tHit;
    if (tw > 0.0 && (t < 0.0 || tw < t)) {
        col = shadeWater(ro, rd, tw);
        tHit = tw;
        col = applyFog(col, ro, rd, tHit);
    } else if (t > 0.0) {
        col = shadeHit(ro, rd, t, true);
        tHit = t;
        col = applyFog(col, ro, rd, tHit);
    } else {
        col = sky(rd);
        tHit = 1e9;
    }
    vec4 cl = clouds(ro, rd, tHit);
    col = mix(col, cl.rgb, cl.a);

    col *= uExposure;
    col = aces(col);
    col = pow(col, vec3(1.0 / 2.2));
    float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = mix(vec3(l), col, uSaturation);
    col = mix(col, smoothstep(0.0, 1.0, col), uContrast);
    vec2 q = gl_FragCoord.xy / uRes;
    col *= 1.0 - uVignette * pow(length(q - 0.5) * 1.3, 2.5);
    col += (hash12(gl_FragCoord.xy + fract(uTime * 7.13) * 100.0) - 0.5) / 255.0;
    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
