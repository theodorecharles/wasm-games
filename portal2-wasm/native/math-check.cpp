// Exercise the portable math replacements in the compiled engine library.
#include "mathlib/mathlib.h"
#include "mathlib/vmatrix.h"
#include "mathlib/ssemath.h"
#include "tier0/threadtools.h"
#include "sse.h"
#include <cstdio>
float FastCos(float);


static bool closeEnough(float a,float b) {return fabsf(a-b)<0.00001f;}
int main(){
    Vector v(3,4,0),zero(0,0,0);
    if (!closeEnough(_SSE_VectorNormalize(v),5) || !closeEnough(v.x,0.6f) ||
        !closeEnough(v.y,0.8f) || v.z!=0 || _SSE_VectorNormalize(zero)!=0) return 1;
    if (!closeEnough(FastCos(0),1) || !closeEnough(FastCos(3.14159265f),-1)) return 2;
    volatile float a=2.5f,b=3.5f;
    if (RoundFloatToInt(-a)!=-2 || RoundFloatToInt(-b)!=-4 ||
        RoundFloatToByte(b)!=4 || RoundFloatToUnsignedLong(a)!=2) return 3;
    intx4 out;
    ConvertStoreAsIntsSIMD(&out,_mm_setr_ps(-3.75f,4.5f,2.99f,-0.25f));
    if (out[0]!=-3 || out[1]!=4 || out[2]!=2 || out[3]!=0) return 4;
    volatile int32 state=12;
    if (ThreadInterlockedExchange(&state,34)!=12 || state!=34) return 5;
    const VMatrix xform(0,-1,0,10, 1,0,0,20, 0,0,1,30, 0,0,0,1);
    const Vector start(4,5,6);
    Vector point=xform*start, direction=xform.ApplyRotation(start);
    if (point.x!=5 || point.y!=24 || point.z!=36 ||
        direction.x!=-5 || direction.y!=4 || direction.z!=6) return 6;
    puts("PASS normalization, cosine, rounding, SIMD, atomic exchange, point and direction transforms");
    return 0;
}
