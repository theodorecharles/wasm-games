#include "PC/jpeg-6/jinclude.h"
#include "PC/jpeg-6/jpeglib.h"
#include "PC/jpeg-6/jerror.h"
#include <stddef.h>

// Guard the reconstructed offsets used in r_jpeg.c.
_Static_assert(sizeof(struct jpeg_compress_struct) == 376, "JPEG compressor ABI");
_Static_assert(offsetof(struct jpeg_compress_struct, next_scanline) == 224, "JPEG write position");
_Static_assert(sizeof(struct jpeg_decompress_struct) == 464, "JPEG decompressor ABI");
_Static_assert(offsetof(struct jpeg_decompress_struct, output_width) == 112, "JPEG width");
_Static_assert(offsetof(struct jpeg_decompress_struct, output_height) == 116, "JPEG height");
_Static_assert(offsetof(struct jpeg_decompress_struct, out_color_components) == 120, "JPEG channels");
_Static_assert(offsetof(struct jpeg_decompress_struct, output_scanline) == 140, "JPEG read position");

static void keep_buffer(j_decompress_ptr decoder) {
  (void)decoder;
}

static boolean end_of_buffer(j_decompress_ptr decoder) {
  static const JOCTET end_marker[] = {0xff, JPEG_EOI};
  WARNMS(decoder, JWRN_JPEG_EOF);
  decoder->src->next_input_byte = end_marker;
  decoder->src->bytes_in_buffer = sizeof(end_marker);
  return TRUE;
}

static void skip_bytes(j_decompress_ptr decoder, long count) {
  struct jpeg_source_mgr *source = decoder->src;
  if (count <= 0) return;
  if ((size_t)count > source->bytes_in_buffer) {
    end_of_buffer(decoder);
    return;
  }
  source->next_input_byte += count;
  source->bytes_in_buffer -= count;
}

void cod2_jpeg_memory_src(void *context, unsigned char *data, int length) {
  j_decompress_ptr decoder = context;
  if (!data || length <= 0) ERREXIT(decoder, JERR_INPUT_EMPTY);
  if (!decoder->src) {
    decoder->src = decoder->mem->alloc_small((j_common_ptr)decoder,
                                            JPOOL_PERMANENT, sizeof(*decoder->src));
  }
  *decoder->src = (struct jpeg_source_mgr){
    .next_input_byte = data,
    .bytes_in_buffer = (size_t)length,
    .init_source = keep_buffer,
    .fill_input_buffer = end_of_buffer,
    .skip_input_data = skip_bytes,
    .resync_to_restart = jpeg_resync_to_restart,
    .term_source = keep_buffer,
  };
}
