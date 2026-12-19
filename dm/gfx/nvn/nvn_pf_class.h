// Runtime MTLPixelFormat classification for FP16 precision safety gating (T-401 Phase 1).
// Host-only header (not in dmsh_chain.py FILES, so adding it does not bump DMSH_CHAIN).
#pragma once
#include <stdint.h>
#include <TargetConditionals.h>
#include <Metal/MTLPixelFormat.h>

typedef enum {
    DM_PF_UNKNOWN = 0,       // Conservative default: treated as NOT half-safe
    DM_PF_HALF_SAFE = 1,     // 8/16-bit normalized/float, packed floats, compressed formats
    DM_PF_F32_COLOR = 2,     // R32Float / RG32Float / RGBA32Float
    DM_PF_DEPTH_STENCIL = 3, // Depth / stencil formats
    DM_PF_INTEGER = 4,       // *Uint / *Sint formats
} dm_pf_class_t;

static inline const char *dm_pf_class_name(dm_pf_class_t c) {
    switch (c) {
    case DM_PF_HALF_SAFE: return "half_safe";
    case DM_PF_F32_COLOR: return "f32_color";
    case DM_PF_DEPTH_STENCIL: return "depth";
    case DM_PF_INTEGER: return "int";
    default: return "unknown";
    }
}

static inline dm_pf_class_t dm_pf_class(MTLPixelFormat pf) {
    switch (pf) {
    case MTLPixelFormatInvalid:
        return DM_PF_UNKNOWN;

    // 32-bit float color formats (require full FP32 precision)
    case MTLPixelFormatR32Float:
    case MTLPixelFormatRG32Float:
    case MTLPixelFormatRGBA32Float:
        return DM_PF_F32_COLOR;

    // Depth & stencil formats
    case MTLPixelFormatDepth16Unorm:
    case MTLPixelFormatDepth32Float:
    case MTLPixelFormatStencil8:
#if TARGET_OS_OSX
    case MTLPixelFormatDepth24Unorm_Stencil8:
    case MTLPixelFormatX24_Stencil8:
#endif
    case MTLPixelFormatDepth32Float_Stencil8:
    case MTLPixelFormatX32_Stencil8:
        return DM_PF_DEPTH_STENCIL;

    // Integer formats (*Uint / *Sint)
    case MTLPixelFormatR8Uint:
    case MTLPixelFormatR8Sint:
    case MTLPixelFormatR16Uint:
    case MTLPixelFormatR16Sint:
    case MTLPixelFormatRG8Uint:
    case MTLPixelFormatRG8Sint:
    case MTLPixelFormatR32Uint:
    case MTLPixelFormatR32Sint:
    case MTLPixelFormatRG16Uint:
    case MTLPixelFormatRG16Sint:
    case MTLPixelFormatRGBA8Uint:
    case MTLPixelFormatRGBA8Sint:
    case MTLPixelFormatRGB10A2Uint:
    case MTLPixelFormatRG32Uint:
    case MTLPixelFormatRG32Sint:
    case MTLPixelFormatRGBA16Uint:
    case MTLPixelFormatRGBA16Sint:
    case MTLPixelFormatRGBA32Uint:
    case MTLPixelFormatRGBA32Sint:
        return DM_PF_INTEGER;

    // 8-bit & 16-bit normalized / sRGB / float / packed float / compressed color formats
    case MTLPixelFormatA8Unorm:
    case MTLPixelFormatR8Unorm:
    case MTLPixelFormatR8Unorm_sRGB:
    case MTLPixelFormatR8Snorm:
    case MTLPixelFormatR16Unorm:
    case MTLPixelFormatR16Snorm:
    case MTLPixelFormatR16Float:
    case MTLPixelFormatRG8Unorm:
    case MTLPixelFormatRG8Unorm_sRGB:
    case MTLPixelFormatRG8Snorm:
    case MTLPixelFormatB5G6R5Unorm:
    case MTLPixelFormatA1BGR5Unorm:
    case MTLPixelFormatABGR4Unorm:
    case MTLPixelFormatBGR5A1Unorm:
    case MTLPixelFormatRG16Unorm:
    case MTLPixelFormatRG16Snorm:
    case MTLPixelFormatRG16Float:
    case MTLPixelFormatRGBA8Unorm:
    case MTLPixelFormatRGBA8Unorm_sRGB:
    case MTLPixelFormatRGBA8Snorm:
    case MTLPixelFormatBGRA8Unorm:
    case MTLPixelFormatBGRA8Unorm_sRGB:
    case MTLPixelFormatRGB10A2Unorm:
    case MTLPixelFormatBGR10A2Unorm:
    case MTLPixelFormatRG11B10Float:
    case MTLPixelFormatRGB9E5Float:
    case MTLPixelFormatRGBA16Unorm:
    case MTLPixelFormatRGBA16Snorm:
    case MTLPixelFormatRGBA16Float:
    case MTLPixelFormatBGR10_XR:
    case MTLPixelFormatBGR10_XR_sRGB:
    case MTLPixelFormatBGRA10_XR:
    case MTLPixelFormatBGRA10_XR_sRGB:
    case MTLPixelFormatGBGR422:
    case MTLPixelFormatBGRG422:
#if TARGET_OS_OSX
    case MTLPixelFormatBC1_RGBA:
    case MTLPixelFormatBC1_RGBA_sRGB:
    case MTLPixelFormatBC2_RGBA:
    case MTLPixelFormatBC2_RGBA_sRGB:
    case MTLPixelFormatBC3_RGBA:
    case MTLPixelFormatBC3_RGBA_sRGB:
    case MTLPixelFormatBC4_RUnorm:
    case MTLPixelFormatBC4_RSnorm:
    case MTLPixelFormatBC5_RGUnorm:
    case MTLPixelFormatBC5_RGSnorm:
    case MTLPixelFormatBC6H_RGBFloat:
    case MTLPixelFormatBC6H_RGBUfloat:
    case MTLPixelFormatBC7_RGBAUnorm:
    case MTLPixelFormatBC7_RGBAUnorm_sRGB:
#endif
    case MTLPixelFormatEAC_R11Unorm:
    case MTLPixelFormatEAC_R11Snorm:
    case MTLPixelFormatEAC_RG11Unorm:
    case MTLPixelFormatEAC_RG11Snorm:
    case MTLPixelFormatEAC_RGBA8:
    case MTLPixelFormatEAC_RGBA8_sRGB:
    case MTLPixelFormatETC2_RGB8:
    case MTLPixelFormatETC2_RGB8_sRGB:
    case MTLPixelFormatETC2_RGB8A1:
    case MTLPixelFormatETC2_RGB8A1_sRGB:
    case MTLPixelFormatASTC_4x4_sRGB:
    case MTLPixelFormatASTC_5x4_sRGB:
    case MTLPixelFormatASTC_5x5_sRGB:
    case MTLPixelFormatASTC_6x5_sRGB:
    case MTLPixelFormatASTC_6x6_sRGB:
    case MTLPixelFormatASTC_8x5_sRGB:
    case MTLPixelFormatASTC_8x6_sRGB:
    case MTLPixelFormatASTC_8x8_sRGB:
    case MTLPixelFormatASTC_10x5_sRGB:
    case MTLPixelFormatASTC_10x6_sRGB:
    case MTLPixelFormatASTC_10x8_sRGB:
    case MTLPixelFormatASTC_10x10_sRGB:
    case MTLPixelFormatASTC_12x10_sRGB:
    case MTLPixelFormatASTC_12x12_sRGB:
    case MTLPixelFormatASTC_4x4_LDR:
    case MTLPixelFormatASTC_5x4_LDR:
    case MTLPixelFormatASTC_5x5_LDR:
    case MTLPixelFormatASTC_6x5_LDR:
    case MTLPixelFormatASTC_6x6_LDR:
    case MTLPixelFormatASTC_8x5_LDR:
    case MTLPixelFormatASTC_8x6_LDR:
    case MTLPixelFormatASTC_8x8_LDR:
    case MTLPixelFormatASTC_10x5_LDR:
    case MTLPixelFormatASTC_10x6_LDR:
    case MTLPixelFormatASTC_10x8_LDR:
    case MTLPixelFormatASTC_10x10_LDR:
    case MTLPixelFormatASTC_12x10_LDR:
    case MTLPixelFormatASTC_12x12_LDR:
    case MTLPixelFormatASTC_4x4_HDR:
    case MTLPixelFormatASTC_5x4_HDR:
    case MTLPixelFormatASTC_5x5_HDR:
    case MTLPixelFormatASTC_6x5_HDR:
    case MTLPixelFormatASTC_6x6_HDR:
    case MTLPixelFormatASTC_8x5_HDR:
    case MTLPixelFormatASTC_8x6_HDR:
    case MTLPixelFormatASTC_8x8_HDR:
    case MTLPixelFormatASTC_10x5_HDR:
    case MTLPixelFormatASTC_10x6_HDR:
    case MTLPixelFormatASTC_10x8_HDR:
    case MTLPixelFormatASTC_10x10_HDR:
    case MTLPixelFormatASTC_12x10_HDR:
    case MTLPixelFormatASTC_12x12_HDR:
        return DM_PF_HALF_SAFE;

    default:
        return DM_PF_UNKNOWN;
    }
}

static inline int dm_pf_is_f32_color(MTLPixelFormat pf) {
    return dm_pf_class(pf) == DM_PF_F32_COLOR;
}

static inline int dm_pf_is_half_safe(MTLPixelFormat pf) {
    return dm_pf_class(pf) == DM_PF_HALF_SAFE;
}

// Returns 1 if any written color render target is a 32-bit float color format.
static inline int dm_pso_has_f32_rt(const uint32_t cfmt[8], uint8_t color_mask) {
    for (int i = 0; i < 8; i++) {
        if (!cfmt[i]) continue;
        if (!(color_mask >> i & 1)) continue;
        if (dm_pf_is_f32_color((MTLPixelFormat)cfmt[i])) return 1;
    }
    return 0;
}

// Conservative check for PSO-time half-precision safety:
// returns 1 only when every active written color attachment is DM_PF_HALF_SAFE.
static inline int dm_pso_half_safe(const uint32_t cfmt[8], uint8_t color_mask, int color_known, int merged) {
    for (int i = 0; i < 8; i++) {
        if (!cfmt[i]) continue;
        if (!merged && color_known && !(color_mask >> i & 1)) continue;
        dm_pf_class_t cls = dm_pf_class((MTLPixelFormat)cfmt[i]);
        if (cls == DM_PF_F32_COLOR || cls == DM_PF_UNKNOWN) return 0;
    }
    return 1;
}
