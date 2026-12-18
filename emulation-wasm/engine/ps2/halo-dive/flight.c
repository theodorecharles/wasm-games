// Halo Dive. A standalone EE game for Play! using GS GIF, SIF RPC and PADMAN.
typedef unsigned int U;
typedef unsigned char B;
typedef struct { U x, y, reg, high; } Quad;
static Quad gif[8192] __attribute__((aligned(64)));
static volatile B sif[0x600] __attribute__((aligned(64)));
extern U getCommandBuffer(void);
extern void sendDma(const volatile void *, U);
#define MMIO(address) (*(volatile U *)(address))
#define WORD(offset) (*(volatile U *)(sif + (offset)))
#define RGB(hex) (0x80000000u | (((hex) >> 16) & 255u) | ((hex) & 0xff00u) | (((hex) & 255u) << 16))
#define WHITE RGB(0xfff7e8)
#define CYAN RGB(0x64fff0)
#define NAVY RGB(0x111533)
#define YELLOW RGB(0xffdb64)
#define CORAL RGB(0xff566b)

static void descriptor(int at, U source, U destination, U size) {
    WORD(at) = source;
    WORD(at+4) = destination;
    WORD(at+8) = size;
    WORD(at+12) = 0;
}
static void rpc(int at, U module, U method, U length, U result, U bytes) {
    WORD(at) = 56;
    WORD(at+8) = 0x8000000a;
    WORD(at+16) = 1;
    WORD(at+20) = (U)sif + at;
    WORD(at+24) = 1;
    WORD(at+32) = method;
    WORD(at+36) = length;
    WORD(at+40) = result;
    WORD(at+44) = bytes;
    WORD(at+52) = module ^ 0xacacacac;
}
static void path(const char *name) {
    int i = 0;
    do { sif[0x408+i] = name[i]; } while (name[i++]);
}
static void padInit(void) {
    U base = (U)sif, cmd = getCommandBuffer();
    sif[0x14a] = 255;
    sif[0x14b] = 255;
    descriptor(0x280, base+0x40, cmd, 20);
    descriptor(0x290, base+0x400, 0xdeadbef0, 512);
    descriptor(0x2a0, base+0x300, cmd, 56);
    descriptor(0x2b0, base+0x60, 0xdeadbef0, 32);
    descriptor(0x2c0, base+0x80, cmd, 56);
    WORD(0x40) = 20;
    WORD(0x48) = 0x80000002;
    WORD(0x50) = base+0x200;
    WORD(0x60) = 0x80000100;
    WORD(0x70) = base+0x100;
    rpc(0x300, 0x80000006, 0, 512, base+0x260, 8);
    rpc(0x80, 0x80000100, 1, 32, base+0x240, 32);
    path("rom0:PADMAN");
    sendDma(sif+0x280, 5);
}
static void chime(int note) {
#ifndef SILENT
    path(note == 0 ? "cdrom0:\\LOW.IRX;1" : note == 1 ? "cdrom0:\\HIT.IRX;1" : "cdrom0:\\HIGH.IRX;1");
    sendDma(sif+0x290, 2);
#else
    (void)note;
#endif
}

// All geometry is drawn by the PS2. Colour words use GS RGBAQ byte order.
static U count, prim;
static inline void put(U reg, U lo, U hi) {
    gif[count++] = (Quad){lo, hi, reg, 0};
}
static inline void vertex(int x, int y) {
    put(5, ((U)(x+1024) << 4) | ((U)(y+1024) << 20), 0);
}
static void rect(int x, int y, int w, int h, U color) {
    if (count > 8186 || w <= 0 || h <= 0) return;
    if (prim != 6) { put(0, 6, 0); prim = 6; }
    put(1, color, 0);
    vertex(x, y);
    vertex(x+w, y+h);
}
static void tri(int x, int y, int u, int v, int a, int b, U color) {
    if (count > 8186) return;
    if (prim != 3) { put(0, 3, 0); prim = 3; }
    put(1, color, 0);
    vertex(x,y);
    vertex(u,v);
    vertex(a,b);
}
static void beginFrame(void) {
    count = 1;
    prim = 0;
    put(0x4c, 10 << 16, 0);
    put(0x4e, 160, 1);
    put(0x18, 1024 << 4, 1024 << 4);
    put(0x40, 639 << 16, 447 << 16);
    put(0x1a, 1, 0);
    put(0x46, 1, 0);
    put(0x47, 3 << 16, 0);
}
static void present(void) {
    gif[0] = (Quad){0x8000 | (count-1), 0x10000000, 0x0e, 0};
    __asm__ volatile("" ::: "memory");
    MMIO(0x1000a010) = (U)gif;
    MMIO(0x1000a020) = count;
    MMIO(0x1000a000) = 0x101;
}

// Compact 5x7 lettering. Draw continuous runs in each row as a single sprite.
static const B glyphs[][7] = {
    {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30},
    {15,16,16,16,16,16,15}, {30,17,17,17,17,17,30},
    {31,16,16,30,16,16,31}, {31,16,16,30,16,16,16},
    {15,16,16,23,17,17,15}, {17,17,17,31,17,17,17},
    {31,4,4,4,4,4,31}, {7,2,2,2,2,18,12},
    {17,18,20,24,20,18,17}, {16,16,16,16,16,16,31},
    {17,27,21,21,17,17,17}, {17,25,25,21,19,19,17},
    {14,17,17,17,17,17,14}, {30,17,17,30,16,16,16},
    {14,17,17,17,21,18,13}, {30,17,17,30,20,18,17},
    {15,16,16,14,1,1,30}, {31,4,4,4,4,4,4},
    {17,17,17,17,17,17,14}, {17,17,17,17,17,10,4},
    {17,17,17,21,21,21,10}, {17,17,10,4,10,17,17},
    {17,17,10,4,4,4,4}, {31,1,2,4,8,16,31},
    {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14},
    {30,1,1,14,16,16,31}, {30,1,1,14,1,1,30},
    {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30},
    {14,16,16,30,17,17,14}, {31,1,2,4,8,8,8},
    {14,17,17,14,17,17,14}, {14,17,17,15,1,1,14}
};
static void glyph(int x, int y, int index, int size, U color) {
    const B *rows = glyphs[index];
    for (int row=0; row<7; ++row) {
        int offset = size > 5 ? (6-row)*2 : 0;
        int mask = rows[row];
        int a = 0;
        while (a<5) {
            if (!(mask & (16>>a))) { ++a; continue; }
            int b = a+1;
            while (b<5 && (mask & (16>>b))) ++b;
            rect(x+offset+a*size, y+row*size, (b-a)*size, size, color);
            a = b;
        }
    }
}
static void text(int x, int y, const char *s, int size, U color) {
    for (; *s; ++s, x += 6*size) {
        if (*s >= 'A' && *s <= 'Z') glyph(x,y,*s-'A',size,color);
        if (*s >= '0' && *s <= '9') glyph(x,y,*s-'0'+26,size,color);
    }
}
static void digits(int x, int y, int n, int width, int size, U color) {
    for (int i=width-1; i>=0; --i) {
        glyph(x+6*size*i,y,26+n%10,size,color);
        n /= 10;
    }
}
static int absolute(int a) { return a < 0 ? -a : a; }
static int clamp(int a, int lo, int hi) { return a < lo ? lo : a > hi ? hi : a; }
static int wave(U t) { return absolute((int)(t&127)-64)-32; }
static void sparkle(int x,int y,int r,U c) {
    rect(x-r,y-1,2*r+1,2,c);
    rect(x-1,y-r,2,2*r+1,c);
}
static int mode, pos, bank, altitude, timer, phase, gate, streak, score, best, hits;
static int boost, flash, feedback, distance, previous;
enum { INTRO, FLY, BREAK, FINISH };
enum { UP=16, RIGHT=32, DOWN=64, LEFT=128, START=8, CROSS=0x4000 };
static const int course[] = {0,-1,-2,0,1,2,1,-1,-2,-1,1,0,2,0,-2,0,-1,1,2,0};
#define GATES ((int)(sizeof(course)/sizeof(course[0])))
static int target(int n) { return 320+course[n]*98; }

static void background(void) {
    static const U sky[] = {
        RGB(0x0c1030),RGB(0x121642),RGB(0x1e1b54),RGB(0x302163),
        RGB(0x46286e),RGB(0x612f7c),RGB(0x803b83),RGB(0xa34783),
        RGB(0xc95682),RGB(0xe6687b),RGB(0xfa8279),RGB(0xffad77)
    };
    for (int i=0;i<12;++i) rect(0,i*16,640,16,sky[i]);
    for (int i=0;i<40;++i) {
        int x=(i*137+49)%640, y=(i*83+31)%119;
        if (i<6 && ((timer+i*21)&63)<24) sparkle(x,y,3,WHITE);
        else rect(x,y,2,2,((timer+i*51)&63)<16 ? WHITE : RGB(0xb29bd6));
    }
    // Dusk sun, clouds, distant ridges and faint trails on the water.
    int sun=456-(pos-320)/24;
    for (int i=-12;i<=12;++i) {
        static const B radius[]={62,62,61,60,58,56,53,50,46,40,34,26,16};
        int r=radius[absolute(i)];
        rect(sun-r,123+5*i,2*r,i<1?5:i<7?4:3,i<0?RGB(0xffec9b):RGB(0xffb36d));
    }
    for (int i=0;i<7;++i) {
        int x=((i*171+timer/5)%780)-100;
        rect(x,101+(i*37)%69,32+i*9,3,RGB(0xffad9a));
        rect(x+14,106+(i*37)%69,18+i*4,2,RGB(0xffcfad));
    }
    for (int i=-1;i<12;++i) {
        int x=i*62-(pos-320)/12;
        int top=121+((i+2)*31)%53;
        tri(x-46,192,x+40,top,x+136,192,RGB(0x643075));
        tri(x+40,top,x+50,192,x+136,192,RGB(0x94447d));
    }
    for (int i=0;i<10;++i) {
        int x=i*78-(pos-320)/6;
        tri(x-96,192,x,146+(i*51)%41,x+96,192,RGB(0x291f55));
    }
    rect(0,192,640,256,RGB(0x12183b));
    rect(0,192,640,82,RGB(0x1b2456));
    rect(0,192,640,32,RGB(0x293468));
    rect(0,192,640,3,RGB(0xff9374));
    for (int i=0;i<22;++i) {
        int y=(i*47+distance/12)&127;
        int x=sun-62+((i*53+y*5)&127);
        rect(x,197+y,6+i,2,i<8 ? RGB(0xfb987f) : RGB(0x8d537f));
    }
    for (int i=-8;i<=8;++i) {
        int x=320+i*140-(pos-320)/4;
        tri(320+i*10,192,x-2,448,x+2,448,RGB(0x2b4e81));
    }
    for (int i=0;i<12;++i) {
        int a=(distance/3+i*85)&1023;
        int y=192+(a*a>>12);
        rect(0,y,640,a>700?2:1,RGB(0x29477c));
    }
    // Edge pylons grow as they pass the player.
    for (int i=0;i<5;++i) {
        int p=(distance/2+205*i)&1023, q=(p*p>>12);
        int y=192+q, h=6+(q>>2);
        for(int side=-1;side<=1;side+=2) {
            int x=320+side*(18+q*2)-(pos-320)/10;
            int w=2+h/8;
            rect(x-w,y-h,w*2,h,RGB(0x151433));
            rect(x-2,y-h,4,h/2,CORAL);
            if (h>23) sparkle(x,y-h,4,WHITE);
        }
    }
}

static void ring(int x, int y, int r, U color) {
    static const int dx[]={64,59,45,24,0,-24,-45,-59,-64,-59,-45,-24,0,24,45,59,64};
    static const int dy[]={0,24,45,59,64,59,45,24,0,-24,-45,-59,-64,-59,-45,-24,0};
    int band = 2 + r/12;
    for(int i=0;i<16;++i) {
        int a=x+dx[i]*r/64, b=y+dy[i]*r/64;
        int c=x+dx[i+1]*r/64, d=y+dy[i+1]*r/64;
        int e=x+dx[i]*(r-band)/64, f=y+dy[i]*(r-band)/64;
        int g=x+dx[i+1]*(r-band)/64, h=y+dy[i+1]*(r-band)/64;
        U shade = (i&3)==0 ? WHITE : color;
        tri(a,b,c,d,e,f,shade);
        tri(e,f,c,d,g,h,shade);
    }
    rect(x-r-6,y-3,12,6,WHITE);
    rect(x+r-6,y-3,12,6,WHITE);
}
static void gates(void) {
    if (gate>=GATES) return;
    int goal=target(gate), dy=(phase*phase)>>10;
    int x=320+((goal-320)*(dy+128))/1152;
    int y=204+dy/9;
    int r=18+dy/16;
    if (gate+1<GATES) ring(320+(target(gate+1)-320)/10,199,10,RGB(0x64a1cb));
    U color = absolute(pos-goal) < 62 ? CYAN : YELLOW;
    ring(x,y,r,color);
    // The chevron marks the hoop's crossing point at flight height.
    tri(goal-12,390,goal+12,390,goal,378,color);
    rect(goal-28,394,56,2,color);
    if (absolute(pos-goal)>62) {
        int direction=pos>goal?-1:1;
        int arrow=pos+direction*56;
        tri(arrow,313,arrow,329,arrow+direction*13,321,YELLOW);
    }
}
static void glider(void) {
    int x=pos, y=315+altitude, lean=bank/2;
    int plume=boost?64:25;
    for(int side=-1;side<=1;side+=2) {
        int s=side, tip=y+s*lean;
        tri(x+s*19,y+9,x+s*31,y+9,x+s*37,y+plume+(timer&7),RGB(0x456bd0));
        tri(x+s*21,y+8,x+s*28,y+8,x+s*32,y+plume-4,boost?YELLOW:CYAN);
        tri(x,y-17,x+s*54,tip+12,x+s*10,y+8,WHITE);
        tri(x+s*2,y-12,x+s*47,tip+12,x+s*19,y+9,RGB(0x87b2dc));
        tri(x+s*6,y-13,x+s*44,tip+9,x+s*27,tip+3,CORAL);
        tri(x+s*7,y+7,x+s*48,tip+13,x+s*15,y+17,RGB(0x36457a));
        tri(x+s*17,y+10,x+s*33,y+14,x+s*22,tip-12,RGB(0xf7606f));
        rect(x+s*25-5,y+9,10,4,boost?YELLOW:CYAN);
        sparkle(x+s*52,tip+10,4,WHITE);
    }
    tri(x-11,y+12,x,y-31,x+11,y+12,WHITE);
    tri(x-7,y+3,x,y-23,x+7,y+3,NAVY);
    tri(x-4,y-3,x,y-21,x+3,y-3,CYAN);
    rect(x-6,y+7,12,10,RGB(0x394679));
    rect(x-4,y+10,8,5,boost?YELLOW:WHITE);
}

static void banner(const char *label,int width) {
    int w=width*18;
    rect(300-w/2,232,w+40,44,NAVY);
    rect(300-w/2,232,w+40,3,CYAN);
    text(322-w/2,244,label,3,WHITE);
}
static void hud(void) {
    if (mode==INTRO) {
        text(196,33,"SUNSET CIRCUIT",3,CYAN);
        text(75,65,"HALO DIVE",9,NAVY);
        text(75,60,"HALO DIVE",9,CORAL);
        text(75,55,"HALO DIVE",9,WHITE);
        banner("ENTER OR K TO FLY",17);
        rect(0,402,640,46,NAVY);
        text(45,418,"ARROWS TO STEER    K TO BOOST    AIM FOR RINGS",2,CYAN);
        return;
    }
    rect(0,0,640,48,NAVY);
    rect(0,47,640,2,RGB(0x40639c));
    text(20,9,"SCORE",2,CYAN); digits(20,26,score,6,2,WHITE);
    text(271,9,"GATE",2,CYAN); digits(269,26,gate,2,2,WHITE);
    text(300,26,"OF 20",2,WHITE);
    text(493,9,"COMBO",2,CYAN); digits(493,26,streak,2,2,WHITE);
    for(int i=0;i<GATES;++i) rect(40+28*i,424,24,5,i<gate?CYAN:RGB(0x344675));
    if (mode==BREAK) { banner("ENTER TO RESUME",15); return; }
    if (mode==FINISH) {
        rect(115,77,410,129,NAVY);
        rect(115,77,410,4,CYAN);
        text(178,99,"COURSE CLEAR",4,WHITE);
        text(166,144,"HITS",2,CYAN); digits(225,144,hits,2,2,WHITE);
        text(282,144,"BEST",2,CYAN); digits(347,144,best,6,2,YELLOW);
        text(173,173,"ENTER OR K TO FLY AGAIN",2,WHITE);
        return;
    }
    if (flash>0) {
        if (feedback==2) text(239,84,"PERFECT",4,YELLOW);
        else if (feedback==1) text(263,84,"CLEAR",4,CYAN);
        else text(276,84,"MISS",4,CORAL);
    }
    if (boost) text(527,394,"BOOST",2,YELLOW);
}

static void update(int pad) {
    int tapped=pad&~previous;
    previous=pad;
    if (mode==INTRO || mode==FINISH) {
        if (!(tapped & (START|CROSS|LEFT|RIGHT))) {
            pos=320+wave(timer/2)*2;
            bank=wave(timer/2+32)/2;
            altitude=wave(timer)/4;
            boost=0;
            distance+=5;
            return;
        }
        mode=FLY;
        pos=320;
        bank=altitude=gate=score=streak=phase=hits=flash=0;
        chime(1);
    } else if (tapped&START) {
        mode=mode==FLY?BREAK:FLY;
    }
    if (mode!=FLY) return;
    int steer=!!(pad&RIGHT)-!!(pad&LEFT);
    boost=!!(pad&CROSS);
    pos=clamp(pos+steer*(boost?7:5),74,566);
    bank+=(steer*24-bank)/3;
    altitude=clamp(altitude+3*(!!(pad&DOWN)-!!(pad&UP)),-30,30);
    if (!(pad&(UP|DOWN))) altitude-=altitude/4;
    if (flash>0) --flash;
    int speed=8+(gate>>2)+boost*6;
    phase+=speed;
    distance+=speed;
    if (phase>=1024) {
        int dx=pos-target(gate);
        int d=dx*dx+altitude*altitude;
        feedback=d<24*24?2:d<62*62?1:0;
        if (feedback) {
            ++streak;
            ++hits;
            score+=feedback*100+25*(streak-1)+boost*50;
        } else streak=0;
        if (score>best) best=score;
        flash=38;
        phase-=1024;
        if (++gate==GATES) mode=FINISH;
        chime(feedback);
    }
}
void flight(void) {
    MMIO(0x12000000)=1;
    // SMODE2 defaults to interlaced frame mode in Play!, halving DISPLAY1.
    // This game draws all 448 lines in each framebuffer.
    MMIO(0x12000020)=0;
    MMIO(0x12000070)=10<<9;
    MMIO(0x12000074)=0;
    MMIO(0x12000080)=0;
    MMIO(0x12000084)=(447<<12)|639;
    padInit();
    for(;;) {
        while (!(MMIO(0x12001000)&8)) {}
        MMIO(0x12001000)=8;
        int pad=(sif[0x14a]|(sif[0x14b]<<8))^65535;
        update(pad);
        if(mode!=BREAK) ++timer;
        beginFrame();
        background();
        if(mode==FLY || mode==BREAK) gates();
        glider();
        hud();
        present();
    }
}
