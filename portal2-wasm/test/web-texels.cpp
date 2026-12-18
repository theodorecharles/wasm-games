#include <assert.h>
#include <string.h>
#include "../native/web-texels.h"

int main() {
    // Two neighboring one-pixel-wide locks inside a padded BGR mip.
    uint8_t bgr[]={1,2,3, 210,114,2, 0,0, 4,5,6, 0,131,252, 0,0};
    uint8_t original[sizeof bgr],dest[8]={};
    memcpy(original,bgr,sizeof bgr);
    browserColorRows(dest,bgr+3,8,1,2,3,false);
    const uint8_t expected[]={2,114,210,255, 252,131,0,255};
    assert(memcmp(dest,expected,sizeof dest)==0);
    assert(memcmp(bgr,original,sizeof bgr)==0);
    const uint8_t bgra[]={1,2,3,0, 4,5,6,64};
    const uint8_t rgba[]={3,2,1,0, 6,5,4,64};
    browserColorRows(dest,bgra,8,2,1,4,true);
    assert(memcmp(dest,rgba,sizeof dest)==0);
    browserColorRows(dest,bgra,8,2,1,4,false);
    assert(dest[0]==3 && dest[4]==6 && dest[3]==255 && dest[7]==255);
}
