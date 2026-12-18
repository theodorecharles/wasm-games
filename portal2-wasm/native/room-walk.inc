// Interactive camera for checking geometry against the loaded world's
// collision hulls. This is independent of the campaign's player entity.
namespace {
struct WalkView {
    IPhysicsCollision *collision=nullptr;
    vcollide_t world={};
    bool solid[256]={};
    Vector spawn,feet;
    float vertical=0,view=64;
    bool crouched=false,grounded=false,jumpHeld=false;
    int impacts=0;

    void close() {
        if (collision) collision->VCollideUnload(&world);
        collision=nullptr;
    }
    bool open(const Vector &start) {
        close();
        collision=static_cast<IPhysicsCollision *>(findService(VPHYSICS_COLLISION_INTERFACE_VERSION,nullptr));
        int size=readLump(files,"maps/sp_a1_intro1.bsp",entities,sizeof(entities),LUMP_PHYSCOLLIDE);
        if (!collision || size<int(sizeof(dphysmodel_t))) return false;
        dphysmodel_t header;
        memcpy(&header,entities,sizeof(header));
        int available=size-sizeof(header);
        if(header.modelIndex || header.dataSize<1 || header.dataSize>available || header.keydataSize<1 ||
           header.keydataSize>available-header.dataSize || header.solidCount<1 || header.solidCount>256) return false;
        collision->VCollideLoad(&world,header.solidCount,entities+sizeof(header),header.dataSize+header.keydataSize);
        if(world.solidCount!=header.solidCount || !world.solids) return false;
        memset(solid,0,sizeof(solid));
        auto *keys=collision->VPhysicsKeyParserCreate(&world);
        if(!keys) return false;
        while(!keys->Finished()) {
            if (!V_stricmp(keys->GetCurrentBlockName(),"staticsolid")) {
                solid_t shape={};
                keys->ParseSolid(&shape,nullptr);
                if(shape.index>=0 && shape.index<world.solidCount)
                    solid[shape.index]=(shape.contents & MASK_PLAYERSOLID)!=0;
            } else keys->SkipBlock();
        }
        collision->VPhysicsKeyParserDestroy(keys);
        spawn=start;
        reset();
        // The world, grates and player clips block the player. Monster clips do not.
        return solid[0] && world.solidCount==4 && solid[1] && solid[2] && !solid[3];
    }
    void reset() {
        feet=spawn;
        vertical=0;view=64;
        grounded=crouched=jumpHeld=false;
        impacts=0;
    }
    float sweep(const Vector &delta,bool duck) {
        Ray_t ray;
        ray.Init(feet,feet+delta,Vector(-16,-16,0),Vector(16,16,duck?36:72));
        float best=1;
        for(int i=0;i<world.solidCount;++i) {
            if(!solid[i]) continue;
            trace_t trace;
            if (!collision->TraceBoxAA(ray,world.solids[i],&trace)) continue;
            if(trace.startsolid || trace.allsolid) return 0;
            best=MIN(best,trace.fraction);
        }
        return clamp(best,0.f,1.f);
    }
    bool move(Vector delta) {
        const float amount=delta.Length();
        if(amount<.0001f) return true;
        float fraction=sweep(delta,crouched);
        // Leave a small gap so that a tangent sweep doesn't start inside a surface.
        feet+=delta*(fraction<1?MAX(0.f,fraction-.0625f/amount):1.f);
        return fraction>=1;
    }
    void step(int keys,float yaw) {
        const float dt=1.f/120;
        bool duck=(keys&16)!=0;
        if(duck || !crouched || sweep(Vector(0,0,.05f),false)>=1) crouched=duck;
        view=Approach(crouched?28.f:64.f,view,240*dt);
        const float a=DEG2RAD(yaw);
        const int forward=!!(keys&1)-!!(keys&2),right=!!(keys&8)-!!(keys&4);
        Vector delta(forward*cosf(a)+right*sinf(a),forward*sinf(a)-right*cosf(a),0);
        if(forward || right) {
            delta*=(crouched?56.f:140.f)*dt/(forward&&right?1.41421356f:1.f);
            if(!move(Vector(delta.x,0,0))) impacts++;
            if(!move(Vector(0,delta.y,0))) impacts++;
        }
        bool jump=(keys&32)!=0;
        const bool launch=jump && grounded && !jumpHeld;
        jumpHeld=jump;
        // A free fall from rest in one tick is smaller than the clearance
        // left by move(). Stay supported until the hull moves off the ledge.
        if(grounded && !launch && sweep(Vector(0,0,-.125f),crouched)<1) return;
        if(launch) vertical=210;
        vertical-=600*dt;
        grounded=false;
        if(!move(Vector(0,0,vertical*dt))) {grounded=vertical<0;vertical=0;}
        if(!feet.IsValid() || feet.z<spawn.z-128) reset();
    }
};
WalkView openingView;
}

extern "C" EMSCRIPTEN_KEEPALIVE int start_walk(float x,float y,float z) {
    return openingView.open(Vector(x,y,z-64))?1:0;
}
// Use the actual BSP world to test the player clip beside the spawn and
// the opposite wall without needing a GPU or wall-clock timing.
extern "C" EMSCRIPTEN_KEEPALIVE int check_walk() {
    auto &p=openingView;
    if(!p.collision) return 0;
    p.reset();
    for(int i=0;i<60;i++) p.step(0,0);
    float floor=p.feet.z;
    int resting=0;
    for(int i=0;i<120;i++) {p.step(0,0);resting+=p.grounded && p.feet.z==floor;}
    for(int i=0;i<90;i++) p.step(1,90);
    float clip=p.feet.y;
    for(int i=0;i<240;i++) p.step(1,-90);
    float bed=p.feet.y;
    // Line up with the centre of the bed, clear of the nightstand.
    for(int i=0;i<42;i++) p.step(1,0);
    float highest=0;
    for(int i=0;i<156;i++) {
        p.step(33,-90);
        highest=MAX(highest,p.feet.z-floor);
    }
    float wall=p.feet.y;
    int contacts=p.impacts;
    snprintf(reinterpret_cast<char *>(input),sizeof(input),
        "{\"floor\":%.3f,\"idle\":%d,\"clip\":%.2f,\"bed\":%.2f,\"wall\":%.2f,\"contacts\":%d,\"jump\":%.2f,\"top\":%.2f,\"landed\":%d}",
        floor,resting,clip,bed,wall,contacts,highest,p.feet.z,int(p.grounded));
    p.reset();
    return 1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int walk_frame(int ticks,int keys,float yaw,float pitch,int width,int height) {
    if(!openingView.collision || ticks<0 || ticks>16 || !IsFinite(yaw) || !IsFinite(pitch)) return -10;
    if(keys&64) openingView.reset();
    for(int i=0;i<ticks;++i) openingView.step(keys,yaw);
    const Vector &pos=openingView.feet;
    const float eye=pos.z+openingView.view;
    int count=retainedRoom ? render_world(pos.x,pos.y,eye,yaw,pitch)
                           : draw_room(pos.x,pos.y,eye,yaw,pitch,width,height,0);
    snprintf(reinterpret_cast<char *>(input),sizeof(input),
       "{\"x\":%.2f,\"y\":%.2f,\"z\":%.2f,\"eye\":%.2f,\"ground\":%d,\"crouch\":%d,\"contacts\":%d}",
       pos.x,pos.y,pos.z,eye,int(openingView.grounded),int(openingView.crouched),openingView.impacts);
    return count;
}
