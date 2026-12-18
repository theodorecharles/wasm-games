"""Select the Open1560 surface, LUT and texture pool translations.

Keep the game's mmdjpeg dependencies when no optional decoder is selected.
The public IJG interface uses its own headers, layouts and memory source.
Both paths run the fixed-point, bottom-up RGB565 conversion.
"""

import hashlib


# Pin the selected control flow, including the private LUT hash initializer.
_PROCEDURES = {
    "?Load@agiSurfaceDesc@@SAPAV1@PAD0HHHH@Z": "677100eb95781da04a112168df9d0fde77751e0860f51820e7eae00106ce656d",
    "?Reload@agiSurfaceDesc@@QAEXPAD0HHPAVStream@@HH@Z": "846810607044e8918cb6b4c6fcd6ba0bc49911ecc04075a8721ad453d0a5f8b7",
    "?GetTexLut@agiPipeline@@QAEPAVagiTexLut@@PAD@Z": "a558207e5696cfd52803d56817a85b22fc5e48a6af0f80c85d185df93243a60c",
    "?Kill@agiTexSheet@@QAEXXZ": "82fc61bc8ec6b7fb15a8f0b5e392ae5fe2e29884b40c20132ac099b976782815",
    "sub_5560A0": "25369df5fbb271d8e8fe384750df9b82d7c288d1980dbb23c9e7c8fa66069f43",
    "?RescaleJpeg@@YAXIIPAEAAUjpeg_decompress_struct@@@Z": "75288bfb7ff21f137cecbbb54e125d343c14323c0ea3bc4292e55b0fc1b64e07",
    "?jpeg_CreateDecompress@@YAXPAUjpeg_decompress_struct@@HI@Z": "a144a397861e2bdecfcffb9b9cd86741efd6d01526b5ce1e0a359ef7217fb977",
    "?jpeg_calc_output_dimensions@@YAXPAUjpeg_decompress_struct@@@Z": "2084bad31c92f5a4340bd7731e321a42491da8d9498bdca29a1d226d58bb8b66",
    "?jpeg_read_scanlines@@YAIPAUjpeg_decompress_struct@@PAPAEI@Z": "5c7f9562aa65759ed6ac7c4560558ddcc2be43b0addeef780d23d38733c3c71f",
    "?jpeg_std_error@@YAPAUjpeg_error_mgr@@PAU1@@Z": "599f5529ebc0390119c55f2296fe55bef36c97ded999efd7ded8fbf7c8de380f",
}

_STORAGE = {
    "?TexLutHash@@3VHashTable@@A": 16,
    "?TEXSHEET@@3VagiTexSheet@@A": 12,
    "?BigPolySet@@3VagiPolySet@@A": 44,
    "?EnvPolySet@agiTexSorter@@2VagiPolySet@@A": 44,
}


def generate(assembly: str) -> str:
    for name, digest in _PROCEDURES.items():
        marker = "\n" + name + " PROC "
        if assembly.count(marker) != 1:
            raise ValueError(f"Expected exactly one {name}")
        start = assembly.index(marker) + 1
        end = assembly.index("\n" + name + " ENDP", start)
        if hashlib.sha256(assembly[start:end].encode()).hexdigest() != digest:
            raise ValueError(f"Unexpected Open1560 texture procedure {name}")
    for name, size in _STORAGE.items():
        if assembly.count(f"\nPUBLIC {name}\n{name} db {size} dup (?)\n") != 1:
            raise ValueError(f"Unexpected Open1560 texture storage {name}")
    for label, value in (("13C", "%s/%s.jpg"), ("14C", "%s/%s.%04d.dds"), ("15C", "%s/%s.dds"),
                         ("1A4", "%s/nbr%s.lut"), ("1E8", "%s/%s.jpg"), ("1F8", "%s/%s.%04d.dds"),
                         ("208", "%s/%s.dds")):
        if f"\nasc_657{label} db '{value}',0\n" not in assembly:
            raise ValueError(f"Unexpected Open1560 texture path at {label}")
    return _PRELUDE + _PIXELS + _SURFACES


_PRELUDE = r'''// Generated from the pinned GPL-3.0 Open1560 sources.
#include "agi/bitmap.h"
#include "agi/error.h"
#include "agi/pipeline.h"
#include "agi/print.h"
#include "agi/texdef.h"
#include "agiworld/texsheet.h"
#include "agiworld/texsort.h"
#include "data7/hash.h"
#include <cstddef>
#include <cstdio>
#ifdef MM1_HAVE_JPEG
#include <setjmp.h>
#include <jpeglib.h>
#else
#include "mmdjpeg/jdapimin.h"
#include "mmdjpeg/jdapistd.h"
#include "mmdjpeg/jdatasrc.h"
#include "mmdjpeg/jerror.h"
#endif
#include "memory/stub.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include <cstring>
#include <type_traits>

static_assert(sizeof(agiTexSheet) == 12 && sizeof(agiTexProp) == 32);
static_assert(sizeof(agiPolySet) == 44 && sizeof(HashTable) == 16);
static_assert(sizeof(agiSurfaceDesc) == 124 && std::is_trivially_copyable_v<agiSurfaceDesc>);
static_assert(offsetof(agiSurfaceDesc, szLut) == 0x20 && offsetof(agiSurfaceDesc, Surface) == 0x24);
static_assert(offsetof(agiSurfaceDesc, PixelFormat) == 0x48 && sizeof(agiPixelFormat) == 32);

agiPolySet agiTexSorter::EnvPolySet {};
agiPolySet BigPolySet {};
agiTexSheet TEXSHEET {};
HashTable TexLutHash {16, "TexLutHash"};

void agiTexSheet::Kill()
{
    // Load owns three independent arts_strdup allocations per entry.
    for (i32 i = 0; i < prop_count_; ++i)
    {
        if (props_[i].Name)
            arts_free(props_[i].Name);
        if (props_[i].AlternateName)
            arts_free(props_[i].AlternateName);
        if (props_[i].Sibling)
            arts_free(props_[i].Sibling);
    }
    prop_count_ = 0;
    delete[] props_;
    props_ = nullptr;
}

RcOwner<agiTexLut> agiPipeline::GetTexLut(aconst char* name)
{
    if (auto* lut = static_cast<agiTexLut*>(TexLutHash.Access(name)))
        return as_owner AddRc(lut);

    Rc<agiTexLut> lut = as_rc CreateTexLut();
    if (!lut || lut->Init(name) != AGI_ERROR_SUCCESS)
        return nullptr;

    TexLutHash.Insert(name, lut.get());
    return as_owner lut;
}

#ifndef MM1_HAVE_JPEG
// mmdjpeg exposes opaque handles. Its v62 ABI checks 0x1B0 at creation.
// Reserve the codec's internal fields and expose just the fields used here.
struct jpeg_error_mgr
{
    u32 words[0x84 / 4];
};

struct jpeg_decompress_struct
{
    jpeg_error_mgr* error;
    u8 common[0x1C - 4];
    u32 imageWidth, imageHeight;
    u8 parameters[0x5C - 0x24];
    u32 outputWidth, outputHeight, colorComponents, outputComponents;
    u8 counters[0x78 - 0x6C];
    u32 scanline;
    u8 internal[0x1B0 - 0x7C];
};

static_assert(sizeof(jpeg_error_mgr) == 0x84 && sizeof(jpeg_decompress_struct) == 0x1B0);
static_assert(offsetof(jpeg_decompress_struct, imageWidth) == 0x1C);
static_assert(offsetof(jpeg_decompress_struct, outputWidth) == 0x5C);
static_assert(offsetof(jpeg_decompress_struct, outputComponents) == 0x68);
static_assert(offsetof(jpeg_decompress_struct, scanline) == 0x78);
#endif

namespace {
'''

_PIXELS = r'''
// The descriptor has already been shifted by "pack". Walk back through
// discarded mip levels, whose areas are four times their successors.
bool ddsRegion(u32 width, u32 height, u32 bits, u32 mipCount, i32 pack,
               i32 fileSize, i32& offset, i32& count)
{
    if (!width || !height || !bits || bits > 32 || fileSize <= 128 || pack < 0 || pack >= 32)
        return false;
    const u32 pixelBytes = (bits + 7) >> 3;
    u64 mip = u64(width) * height;
    u32 remaining = u32(fileSize) - 128;
    if (mip > remaining / pixelBytes)
        return false;
    mip *= pixelBytes;
    const u64 first = mip;
    for (i32 i = 0; i < pack; ++i)
    {
        mip *= 4;
        if (mip + first > remaining)
            return false;
        remaining -= static_cast<u32>(mip);
    }
    // agiSWTexDef::BeginGfx copies bytes from a bare pointer. Its first
    // level uses the two floor-log2 dimensions, independent of pixel size.
    // The last two levels are omitted, even if present in the file.
    u64 upload = 1;
    for (auto dim : {width, height})
        while ((dim >>= 1) != 0)
            upload *= 2;
    u64 available = remaining;
    for (u32 i = 2; i < mipCount && upload; ++i, upload >>= 2)
    {
        if (upload > available)
            return false;
        available -= upload;
    }
    count = static_cast<i32>(remaining);
    offset = fileSize - count;
    return true;
}

void annotate(u8* dest, u32 width, u32 height, u32 bits, const char* name, const u8* font)
{
    if (height < 8 || (bits != 8 && bits != 16))
        return;
    const u32 stride = bits / 8;
    for (u32 left = 0; *name && left < width; left += 8, ++name)
    {
        const u8 glyph = static_cast<u8>(*name);
        if (glyph < 32 || glyph > 127)
            continue;
        const u8* rows = font + (glyph - 32) * 8;
        for (u32 y = 0; y < 8; ++y)
            for (u32 x = 0; x < 8 && left + x < width; ++x)
                std::memset(dest + (y * width + left + x) * stride, rows[y] & (0x80 >> x) ? 255 : 0, stride);
    }
}

u32 jpegStep(u32 source, u32 dest)
{
    // The original 17.15 step is biased down by one unit so that the
    // final bilinear sample's right/bottom neighbour stays in range.
    if (dest <= 1 || source <= 1)
        return 0;
    const u32 step = ((source - 1) << 15) / (dest - 1);
    return step ? step - 1 : 0;
}

void write565(u8* dest, u32 red, u32 green, u32 blue)
{
    const u16 value = static_cast<u16>(((red & 0xF8) << 8) | ((green & 0xFC) << 3) | (blue >> 3));
    std::memcpy(dest, &value, sizeof(value));
}

// The two most recent scanlines suffice even when downscaling. Keep the
// exact per-weight shifts before the component sum to match RescaleJpeg.
template <typename ReadRow>
bool rescaleRows(u32 sourceWidth, u32 sourceHeight, u32 width, u32 height,
                 u8* dest, u8* scratch, ReadRow readRow)
{
    u8* upper = scratch;
    u8* lower = scratch + sourceWidth * 3;
    const bool same = sourceWidth == width && sourceHeight == height;
    const u32 stepX = jpegStep(sourceWidth, width);
    const u32 stepY = jpegStep(sourceHeight, height);
    u32 consumed = 0;
    for (u32 y = 0, v = 0; y < height; ++y, v += stepY)
    {
        u8* row = dest + (height - 1 - y) * width * 2;
        if (same)
        {
            if (!readRow(upper))
                return false;
            for (u32 x = 0; x < width; ++x)
                write565(row + x * 2, upper[x * 3], upper[x * 3 + 1], upper[x * 3 + 2]);
            continue;
        }
        const u32 need = std::min((v >> 15) + 2, sourceHeight);
        while (consumed < need)
        {
            std::swap(upper, lower);
            if (!readRow(lower))
                return false;
            ++consumed;
        }
        const u8* top = sourceHeight == 1 ? lower : upper;
        const u32 fy = v & 0x7FFF;
        for (u32 x = 0, u = 0; x < width; ++x, u += stepX)
        {
            const u32 i = (u >> 15) * 3;
            const u32 j = sourceWidth == 1 ? i : i + 3;
            const u32 fx = u & 0x7FFF;
            const u32 tl = ((32768 - fx) * (32768 - fy)) >> 15;
            const u32 tr = (fx * (32768 - fy)) >> 15;
            const u32 bl = ((32768 - fx) * fy) >> 15;
            const u32 br = (fx * fy) >> 15;
            auto channel = [&](u32 c) {
                return (top[i+c] * tl + top[j+c] * tr + lower[i+c] * bl + lower[j+c] * br) >> 15;
            };
            write565(row + x * 2, channel(0), channel(1), channel(2));
        }
    }
    return true;
}
'''

_SURFACES = r'''
#ifdef MM1_HAVE_JPEG
// Public IJG structures must never be passed through the mmdjpeg v62 ABI.
// Only the matching public header may allocate or access these objects.
static_assert(BITS_IN_JSAMPLE == 8 && sizeof(JSAMPLE) == 1);
struct JpegError
{
    jpeg_error_mgr base {};
    jmp_buf jump;
};
static_assert(std::is_standard_layout_v<JpegError> && offsetof(JpegError, base) == 0);

void jpegFailure(j_common_ptr context)
{
    longjmp(reinterpret_cast<JpegError*>(context->err)->jump, 1);
}

struct JpegReader
{
    JpegError error {};
    jpeg_decompress_struct image {};
    Ptr<u8[]> rows, pixels;
    u32 width = 0, height = 0;

    ~JpegReader()
    {
        if (image.mem)
            jpeg_destroy_decompress(&image);
    }

    // All owners live in the calling frame. No automatic object requiring a
    // destructor is live between setjmp and any decoder call that can fail.
    bool decode(const u8* data, usize length, u32 desiredWidth, u32 desiredHeight)
    {
        image.err = jpeg_std_error(&error.base);
        error.base.error_exit = jpegFailure;
        if (setjmp(error.jump))
            return false;

        jpeg_create_decompress(&image);
        jpeg_mem_src(&image, data, length);
        if (jpeg_read_header(&image, TRUE) != JPEG_HEADER_OK)
            return false;
        image.out_color_space = JCS_RGB;
        width = desiredWidth ? desiredWidth : image.image_width;
        height = desiredHeight ? desiredHeight : image.image_height;
        if (!width || !height || u64(width) * height > 0x3FFFFFFFu || !jpeg_start_decompress(&image))
            return false;

        const u32 sw = image.output_width, sh = image.output_height;
        if (!sw || !sh || sw > 65535 || sh > 65535 || image.output_components != 3)
            return false;
        rows.reset(new u8[sw * 6]);
        pixels.reset(new u8[width * height * 2]);
        auto read = [&](u8* row) { return jpeg_read_scanlines(&image, &row, 1) == 1; };
        if (!rescaleRows(sw, sh, width, height, pixels.get(), rows.get(), read))
            return false;
        while (image.output_scanline < sh)
            if (!read(rows.get()))
                return false;

        // IJG can synthesize EOI for truncated memory input. Do not publish
        // that partial image as a successful texture load.
        return jpeg_finish_decompress(&image) && error.base.num_warnings == 0;
    }
};
#else
} // namespace

void RescaleJpeg(u32 width, u32 height, u8* dest, jpeg_decompress_struct& image)
{
    const u32 sw = image.outputWidth, sh = image.outputHeight;
    if (!sw || !sh || sw > 65535 || sh > 65535 || image.outputComponents != 3 ||
        !width || !height || u64(width) * height > 0x3FFFFFFFu)
        Quitf("Invalid JPEG surface");

    auto rows = arnewa u8[sw * 6];
    auto read = [&](u8* row) { return jpeg_read_scanlines(&image, &row, 1) == 1; };
    if (!rescaleRows(sw, sh, width, height, dest, rows.get(), read))
        Quitf("Incomplete JPEG scanline");
    // A one-row output may not have sampled the final source row.
    while (image.scanline < sh)
        if (!read(rows.get()))
            Quitf("Incomplete JPEG scanline");
}

namespace {
struct JpegReader
{
    jpeg_error_mgr errors {};
    jpeg_decompress_struct image {};

    explicit JpegReader(Stream& file)
    {
        image.error = jpeg_std_error(&errors);
        jpeg_CreateDecompress(&image, 62, sizeof(image));
        jpeg_stdio_src(&image, &file);
    }

    ~JpegReader() { jpeg_destroy_decompress(&image); }
};
#endif

bool readJpeg(agiSurfaceDesc& desc, Stream& file, i32 width, i32 height, bool initial)
{
    const bool resize = width && height;
    if (resize && (width < 0 || height < 0))
        return false;
#ifdef MM1_HAVE_JPEG
    const i32 length = file.Size();
    if (length <= 0 || file.Seek(0) != 0)
        return false;
    auto encoded = arnewa u8[length];
    if (file.Read(encoded.get(), length) != length)
        return false;
    JpegReader reader;
    const u32 desiredWidth = resize ? u32(width) : (initial ? 0 : desc.Width);
    const u32 desiredHeight = resize ? u32(height) : (initial ? 0 : desc.Height);
    if (!reader.decode(encoded.get(), length, desiredWidth, desiredHeight))
        return false;
    const u32 w = reader.width, h = reader.height;
    auto& pixels = reader.pixels;
#else
    JpegReader reader(file);
    auto& image = reader.image;
    if (jpeg_read_header(&image, 1) != 1)
        return false;

    const u32 w = resize ? u32(width) : (initial ? image.imageWidth : desc.Width);
    const u32 h = resize ? u32(height) : (initial ? image.imageHeight : desc.Height);
    if (!w || !h || u64(w) * h > 0x3FFFFFFFu || !jpeg_start_decompress(&image))
        return false;

    auto pixels = arnewa u8[w * h * 2];
    RescaleJpeg(w, h, pixels.get(), image);
    if (!jpeg_finish_decompress(&image))
        return false;
#endif

    desc.Width = w;
    desc.Height = h;
    if (initial)
    {
        desc.Flags = AGISD_WIDTH | AGISD_HEIGHT;
        desc.Pitch = static_cast<i32>(w * 2);
        desc.PixelFormat = PixelFormat_R5G6B5;
    }
    desc.Surface = pixels.release();
    return true;
}

// The caller needs the winning directory when resolving a paletted DDS.
// JPEG takes priority *within each* directory, even for indexed names.
Ptr<Stream> openTexture(const char* name, const char*& directory, i32 index, bool verbose, bool& jpeg)
{
    char path[128];
    for (;;)
    {
        int n = std::snprintf(path, sizeof(path), "%s/%s.jpg", directory, name);
        if (n < 0 || n >= static_cast<int>(sizeof(path)))
            return nullptr;
        if (auto file = as_ptr arts_fopen(path, "r"))
        {
            jpeg = true;
            return file;
        }
        n = index ? std::snprintf(path, sizeof(path), "%s/%s.%04d.dds", directory, name, index)
                  : std::snprintf(path, sizeof(path), "%s/%s.dds", directory, name);
        if (n < 0 || n >= static_cast<int>(sizeof(path)))
            return nullptr;
        if (auto file = as_ptr arts_fopen(path, "r"))
            return file;
        if (verbose)
            Displayf("Image file '%s' not found.", path);

        // BitmapSearchPath is a single string in bitmap.cpp. Only the
        // texture paths include an additional NUL after the last entry.
        if (directory == BitmapSearchPath)
            return nullptr;
        directory += std::strlen(directory) + 1;
        if (!*directory)
            return nullptr;
    }
}
} // namespace

Owner<agiSurfaceDesc> agiSurfaceDesc::Load(aconst char* name, aconst char* path,
                                          i32 index, i32 pack, i32 width, i32 height)
{
    bool jpeg = false;
    auto file = openTexture(name, path, index, fsVerbose, jpeg);
    if (!file)
    {
        if (fsVerbose)
            Errorf("Image %s not found.", name);
        return nullptr;
    }
    if (jpeg)
    {
        auto desc = arnew agiSurfaceDesc {};
        if (!readJpeg(*desc, *file, width, height, true))
            return nullptr;
        return as_owner desc;
    }

    if (fsVerbose)
        Displayf("Loading %s/%s (pack=%d)...", path, name, pack);
    u32 magic {};
    if (file->Read(&magic, 4) != 4 || magic != 0x20534444u || pack < 0 || pack >= 32)
        return nullptr;

    auto desc = arnew agiSurfaceDesc {};
    if (file->Read(desc.get(), 124) != 124 || desc->MipMapCount < u32(pack))
        return nullptr;
    desc->MipMapCount -= pack;
    desc->Width >>= pack;
    desc->Height >>= pack;
    desc->Surface = nullptr;
    desc->Reload(name, path, index, pack, file.release(), 0, 0);
    if (!desc->Surface)
        return nullptr;

    if (desc->PixelFormat.Flags & AGIPF_PALETTEINDEXED8)
    {
        char lut[128];
        const int n = std::snprintf(lut, sizeof(lut), "%s/nbr%.4s.lut", path, desc->szLut);
        if (n < 0 || n >= static_cast<int>(sizeof(lut)))
        {
            desc->Unload();
            return nullptr;
        }
        desc->lpLut = as_raw Pipe()->GetTexLut(lut);
    }
    return as_owner desc;
}

void agiSurfaceDesc::Reload(aconst char* name, aconst char* path, i32 index, i32 pack,
                            Stream* input, i32 width, i32 height)
{
    ArAssert(reinterpret_cast<usize>(this) != 0, "this");
    if (Surface)
        return;

    // Load transfers the already-open DDS to Reload. The standalone call
    // searches from the beginning and may reopen a JPEG instead.
    bool jpeg = false;
    Ptr<Stream> file {input};
    if (!file)
        file = openTexture(name, path, index, false, jpeg);
    if (!file)
        Quitf("Reload of '%s' failed.", name);
    if (jpeg)
    {
        if (!readJpeg(*this, *file, width, height, false))
            Quitf("Reload of '%s' failed.", name);
        return;
    }

    i32 offset, count;
    if (!ddsRegion(Width, Height, PixelFormat.RGBBitCount, MipMapCount, pack, file->Size(), offset, count) ||
        file->Seek(offset) != offset)
        return;
    auto pixels = arnewa u8[count];
    if (file->Read(pixels.get(), count) != count)
        return;
    if (AnnotateTextures)
        annotate(pixels.get(), Width, Height, PixelFormat.RGBBitCount, name, CharSet);
    Surface = pixels.release();
}
'''
