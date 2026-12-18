// Handle the same variable-length model records as CollisionBSPData_LoadPhysics,
// with explicit length checks before passing an owner file to VPhysics.
namespace {
struct LevelCounters {
    int models=0, shapes=0, solids=0, fluids=0, worlds=0;
    float floor=0, resting=0, walked=0, feet=0;
    bool hit=false;
};

int dropAtSpawn(IPhysicsEnvironment *env, CPhysCollide *base, int material,
                const Vector &start, LevelCounters &counts)
{
    objectparams_t params={};
    params.pName="world";
    params.mass=1;
    params.inertia=1;
    params.enableCollisions=true;
    env->SetGravity(Vector(0,0,-600));
    env->SetSimulationTimestep(1.f/60);
    if (!env->CreatePolyObjectStatic(base,material,Vector(0,0,0),QAngle(0,0,0),&params)) return -40;
    params.pName="drop";
    auto *body=env->CreateSphereObject(4,material,start,QAngle(0,0,0),&params,false);
    if (!body) return -41;
    body->Wake();
    for(int i=0;i<180;++i) {
        env->Simulate(1.f/60);
        Vector position;
        body->GetPosition(&position,nullptr);
        if (!position.IsValid() || position.z<counts.floor+3 ||
            (i==10 && position.z>=start.z) ||
            (i>=150 && fabsf(position.z-counts.floor-4)>1)) return -42;
        counts.resting=position.z;
    }
    env->DestroyObject(body);
    return 1;
}

// Follow the same two-box setup and swaps used by the server player.
int moveAtSpawn(IPhysicsEnvironment *env,IPhysicsCollision *models,int material,
                const Vector &spawn,LevelCounters &counts)
{
    if (material<0) return -43;
    objectparams_t params={nullptr,85,1e24f,.1f,.1f,.05f,"player",nullptr,0,0,false};
    IPhysicsObject *hulls[2]={};
    for (int i=0;i<2;++i) {
        auto *shape=models->BBoxToCollide(Vector(-16,-16,0),Vector(16,16,i?36:72));
        if (!shape) return -44;
        hulls[i]=env->CreatePolyObject(shape,material,spawn,QAngle(0,0,0),&params);
        if (!hulls[i]) return -45;
        hulls[i]->SetCallbackFlags(CALLBACK_GLOBAL_COLLISION|CALLBACK_SHADOW_COLLISION);
    }
    auto *ctl=env->CreatePlayerController(hulls[0]);
    if (!ctl) return -46;
    ctl->SetPushMassLimit(350);
    ctl->SetPushSpeedLimit(50);
    const float step=1.f/60;
    Vector position=spawn;
    ctl->Update(spawn,Vector(0,0,0),step,false,nullptr);
    int status=1;
    for (int phase=0;phase<3;++phase) {
        const int slot=phase%2;
        auto *current=hulls[slot];
        Vector velocity(0,0,0);
        current->SetPosition(position,QAngle(0,0,0),true);
        current->SetVelocity(&velocity,nullptr);
        hulls[1-slot]->EnableCollisions(false);
        ctl->SetObject(current);
        current->EnableCollisions(true);
        if (ctl->GetObject()!=current || hulls[1-slot]->IsCollisionEnabled()) {status=-47;break;}
        for (int i=0;i<40;++i) {
            Vector target=spawn+Vector(phase*4+(i+1)*.1f,0,0);
            target.z=counts.floor+.5f;
            ctl->Update(target,Vector(6,0,0),step,true,nullptr);
            env->Simulate(step);
            ctl->GetShadowPosition(&position,nullptr);
            if (!position.IsValid() || position.z<counts.floor-1) {status=-48;break;}
        }
        if (status<0) break;
        counts.walked=position.x-spawn.x;
        counts.feet=position.z;
        printf("Player hull %d, distance %.3f, feet %.3f, contacts %u\n",slot,counts.walked,
            counts.feet,unsigned(ctl->GetContactState(0)));
        if (fabsf(counts.walked-4*(phase+1))>1 || fabsf(position.z-counts.floor)>1) {status=-49;break;}
    }
    env->DestroyPlayerController(ctl);
    for (auto *body:hulls) env->DestroyObject(body);
    return status;
}

int readShapes(IPhysicsCollision *models,IPhysicsSurfaceProps *props,vcollide_t &shapes,
               int index, const Vector &origin, bool opening, LevelCounters &counts)
{
    // The BSP keys identify which shapes are solids and which are fluids.
    bool seen[256]={};
    IVPhysicsKeyParser *keys=models->VPhysicsKeyParserCreate(&shapes);
    if (!keys) return -25;
    int n=0;
    while (!keys->Finished()) {
        const char *type=keys->GetCurrentBlockName();
        int id=-1;
        if (!V_stricmp(type,"staticsolid") || !V_stricmp(type,"solid")) {
            solid_t solid={};
            keys->ParseSolid(&solid,nullptr);
            if(index==0 && (!solid.contents || (solid.index==0 && !(solid.contents&MASK_PLAYERSOLID)))) break;
            id=solid.index;
            ++counts.solids;
        } else if (!V_stricmp(type,"fluid")) {
            fluid_t fluid;
            keys->ParseFluid(&fluid,nullptr);
            id=fluid.index;
            ++counts.fluids;
        } else if (!V_stricmp(type,"materialtable")) {
            int table[128]={};
            keys->ParseSurfaceTable(table,nullptr);
            props->SetWorldMaterialIndexTable(table,128);
            continue;
        } else {
            keys->SkipBlock();
            continue;
        }
        if (id<0 || id>=shapes.solidCount || seen[id]) break;
        seen[id]=true;
        ++n;
    }
    models->VPhysicsKeyParserDestroy(keys);
    if (n!=shapes.solidCount) return -26;
    for (int i=0;i<n;i++) {
        auto *shape=shapes.solids[i];
        if (!shape) return -27;
        float radius=models->CollideGetRadius(shape);
        if (!IsFinite(radius) || radius<=0) return -28;
        Vector low,high;
        models->CollideGetAABB(&low,&high,shape,Vector(0,0,0),QAngle(0,0,0));
        if (!low.IsValid() || !high.IsValid() || low.x>=high.x || low.y>=high.y || low.z>=high.z) return -29;
    }
    if (index!=0) return 1;
    counts.worlds=n;
    Vector start=origin+Vector(0,0,32);
    Ray_t ray;
    trace_t trace;
    // The Chapter 6 shaft is 12,288 units deep. Trace to the map boundary.
    ray.Init(start,Vector(origin.x,origin.y,MIN_COORD_FLOAT));
    counts.hit=models->TraceBoxAA(ray,shapes.solids[0],&trace) && !trace.startsolid && trace.endpos.IsValid();
    if (counts.hit) counts.floor=trace.endpos.z;
    if (!opening) return 1;
    if (!counts.hit || fabsf(counts.floor-28)>.1f) return -30;
    auto *env=physics->CreateEnvironment();
    if (!env) return -31;
    int status=dropAtSpawn(env,shapes.solids[0],props->GetSurfaceIndex("default"),start,counts);
    if (status>0) status=moveAtSpawn(env,models,props->GetSurfaceIndex("player"),origin,counts);
    physics->DestroyEnvironment(env);
    return status;
}
}

extern "C" EMSCRIPTEN_KEEPALIVE int inspect_collision(float x,float y,float z)
{
    if (!readLump || !physicsReady) return -1;
    const char *path=reinterpret_cast<const char *>(input);
    const int size=readLump(files,path,entities,sizeof(entities),LUMP_PHYSCOLLIDE);
    if (size<=0) return -2;
    auto *models=static_cast<IPhysicsCollision *>(findService(VPHYSICS_COLLISION_INTERFACE_VERSION,nullptr));
    auto *props=static_cast<IPhysicsSurfaceProps *>(findService(VPHYSICS_SURFACEPROPS_INTERFACE_VERSION,nullptr));
    if (!models || !props) return -3;
    LevelCounters counts;
    bool used[MAX_MAP_MODELS]={};
    int offset=0;
    for (;;) {
        dphysmodel_t model;
        if (size-offset<int(sizeof(model))) return -4;
        memcpy(&model,entities+offset,sizeof(model));
        offset+=sizeof(model);
        if (model.modelIndex==-1 && model.dataSize==-1) break;
        if (model.modelIndex<0 || model.modelIndex>=MAX_MAP_MODELS || used[model.modelIndex]) return -5;
        used[model.modelIndex]=true;
        if (model.solidCount<1 || model.solidCount>256 || model.dataSize<=0 || model.dataSize>size-offset ||
            model.keydataSize<1 || model.keydataSize>size-offset-model.dataSize) return -6;
        const int length=model.dataSize+model.keydataSize;
        const char *bytes=entities+offset;
        if (bytes[length-1]!=0) return -7;
        int cursor=0;
        for (int j=0;j<model.solidCount;++j) {
            if (model.dataSize-cursor<80) return -8;
            int len;
            memcpy(&len,bytes+cursor,4);
            if (len<76 || len>model.dataSize-cursor-4 || memcmp(bytes+cursor+4,"VPHY",4) ||
                memcmp(bytes+cursor+76,"IVPS",4)) return -9;
            cursor+=len+4;
        }
        if (cursor!=model.dataSize) return -10;
        vcollide_t shapes={};
        models->VCollideLoad(&shapes,model.solidCount,bytes,length);
        const bool valid=shapes.solids && shapes.solidCount==model.solidCount && shapes.pKeyValues &&
            shapes.descSize==model.keydataSize && !memcmp(shapes.pKeyValues,bytes+model.dataSize,model.keydataSize);
        int result=valid ? readShapes(models,props,shapes,model.modelIndex,Vector(x,y,z),
            !strcmp(path,"maps/sp_a1_intro1.bsp"),counts) : -11;
        models->VCollideUnload(&shapes);
        if (result<0) return result;
        if (shapes.solids || shapes.pKeyValues || shapes.pUserData) return -12;
        ++counts.models;
        counts.shapes+=model.solidCount;
        offset+=length;
    }
    if (offset!=size || !used[0] || counts.solids+counts.fluids!=counts.shapes) return -13;
    snprintf(reinterpret_cast<char *>(input),sizeof(input),
        "{\"models\":%d,\"shapes\":%d,\"solids\":%d,\"fluids\":%d,\"world\":%d,"
        "\"hit\":%s,\"floor\":%.4f,\"resting\":%.4f,\"walked\":%.3f,\"feet\":%.3f}", counts.models,counts.shapes,
        counts.solids,counts.fluids,counts.worlds,counts.hit?"true":"false",counts.floor,counts.resting,counts.walked,counts.feet);
    return size;
}
