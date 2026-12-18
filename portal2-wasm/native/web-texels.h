#pragma once
#include <stddef.h>
#include <stdint.h>

// Direct3D stores these little-endian texture words in B, G, R, A/X order.
// Write only a private staging rectangle. The texture and its mip backing can
// be read again by Source or re-uploaded following a partial surface update.
static inline void browserColorRows(uint8_t *dest,const uint8_t *src,size_t pitch,
        size_t width,size_t height,unsigned bytes,bool alpha) {
    for(size_t y=0;y<height;y++) {
        const uint8_t *pixel=src+y*pitch;
        for(size_t x=0;x<width;x++,pixel+=bytes,dest+=4) {
            dest[0]=pixel[2];
            dest[1]=pixel[1];
            dest[2]=pixel[0];
            dest[3]=alpha?pixel[3]:255;
        }
    }
}
