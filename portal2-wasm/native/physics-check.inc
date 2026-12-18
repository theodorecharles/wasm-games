// Exercise the game-facing interfaces through the linked dynamic module.
// A successful build alone cannot catch virtual slot or IVP math differences.
namespace {
int testSimulation(IPhysicsEnvironment *world, IPhysicsCollision *models, int material)
{
    CPhysCollide *box = models->BBoxToCollide(Vector(-8,-8,-8),Vector(8,8,8));
    if (!box) return -10;
    Ray_t ray;
    trace_t trace;
    ray.Init(Vector(-32,0,0),Vector(32,0,0),Vector(-2,-2,-2),Vector(2,2,2));
    if (!models->TraceBoxAA(ray,box,&trace) || fabsf(trace.fraction-22.f/64.f)>.02f) return -11;
    const float hit = trace.fraction;
    ray.Init(Vector(-32,14,0),Vector(32,14,0),Vector(-2,-2,-2),Vector(2,2,2));
    if (models->TraceBoxAA(ray,box,&trace) || trace.fraction!=1.f) return -12;
    models->DestroyCollide(box);
    box=models->BBoxToCollide(Vector(-128,-128,-8),Vector(128,128,8));
    if (!box) return -21;
    objectparams_t params = {};
    params.mass=2.f;
    params.inertia=1.f;
    params.rotInertiaLimit=.05f;
    params.enableCollisions=true;
    params.pName="physics-check";
    const float step=1.f/60.f;
    world->SetSimulationTimestep(step);
    world->SetGravity(Vector(0,0,-600));
    world->SetAlternateGravity(Vector(0,0,180));
    world->SetPredicted(true);
    auto *floor=world->CreatePolyObjectStatic(box,material,Vector(0,0,0),QAngle(0,0,0),&params);
    auto *a=world->CreateSphereObject(3,material,Vector(0,0,64),QAngle(0,0,0),&params,false);
    auto *b=world->CreateSphereObject(3,material,Vector(32,0,64),QAngle(0,0,0),&params,false);
    if (!floor || !a || !b || !a->GetPredictedInterface() || floor->GetPredictedInterface()) return -13;
    a->SetSphereRadius(4);
    a->SetCollisionHints(3);
    b->SyncWith(a);
    if (fabsf(a->GetSphereRadius()-4)>.001f || fabsf(b->GetSphereRadius()-4)>.001f ||
        b->GetCollisionHints()!=3) return -14;
    a->Wake();
    b->SetUseAlternateGravity(true);
    b->Wake();
    Vector pa,pb,va,restored,velocity;
    for (int i=1;i<=12;i++) {
        world->SetPredictionCommandNum(i);
        world->Simulate(step);
        if (i==6) {
            a->GetPosition(&pa,nullptr);
            b->GetPosition(&pb,nullptr);
            a->GetVelocity(&va,nullptr);
        }
    }
    if (!(pa.z<63 && pb.z>64 && va.z<0) || world->GetPredictionCommandNum()!=12) return -15;
    world->SetPredictionCommandNum(6);
    a->GetPredictedInterface()->SetErrorDelta_Position(Vector(1,0,0));
    a->GetPredictedInterface()->SetErrorDelta_Velocity(Vector(2,0,0));
    world->RestorePredictedSimulation();
    a->GetPosition(&restored,nullptr);
    a->GetVelocity(&velocity,nullptr);
    if (!restored.IsValid() || !velocity.IsValid() || (restored-pa-Vector(1,0,0)).Length()>.02f ||
        (velocity-va-Vector(2,0,0)).Length()>.02f) return -16;
    world->DoneReferencingPreviousCommands(7);
    a->SetPosition(Vector(0,0,70),QAngle(0,0,0),true);
    world->RestorePredictedSimulation();
    a->GetPosition(&restored,nullptr);
    if (fabsf(restored.z-70.f)>.01f) return -17;
    world->DestroyObject(b);
    world->SetPredictionCommandNum(12);
    world->RestorePredictedSimulation();
    world->SetPredicted(false);
    if (a->GetPredictedInterface()) return -18;
    a->GetPosition(&restored,nullptr);
    a->GetVelocity(&velocity,nullptr);
    auto *control=world->CreateSphereObject(4,material,Vector(-32,0,restored.z),QAngle(0,0,0),&params,false);
    auto *resized=world->CreateSphereObject(3,material,Vector(32,0,restored.z),QAngle(0,0,0),&params,false);
    resized->SetSphereRadius(4);
    velocity.x=0;
    IPhysicsObject *twins[]={control,resized};
    for (auto *body : twins) {
        body->SetVelocityInstantaneous(&velocity,nullptr);
        body->Wake();
    }
    for (int i=0;i<90;++i) world->Simulate(step);
    a->GetPosition(&restored,nullptr);
    if (!restored.IsValid() || restored.z<11 || restored.z>13) return -19;
    // Drop both a stock and a resized sphere vertically. A body with a
    // horizontal correction rolls after impact, so use a wide floor.
    Vector cp,rp;
    control->GetPosition(&cp,nullptr);
    resized->GetPosition(&rp,nullptr);
    if (!cp.IsValid() || !rp.IsValid() || fabsf(cp.x+32)>.01f || fabsf(rp.x-32)>.01f ||
        fabsf(cp.z-rp.z)>.02f || cp.z<11 || cp.z>13) return -22;
    world->ForceObjectsToSleep(twins,2);
    world->Simulate(step);
    if (!control->IsAsleep() || !resized->IsAsleep()) return -23;
    world->DestroyObject(control);
    world->DestroyObject(resized);
    world->DestroyObject(a);
    world->DestroyObject(floor);
    world->DestroyCollideOnDeadObjectFlush(box);
    world->Simulate(step);
    if (world->IsCollisionModelUsed(box)) return -20;
    snprintf(reinterpret_cast<char *>(input),sizeof(input),
        "{\"hit\":%.5f,\"downZ\":%.4f,\"upZ\":%.4f,\"floorZ\":%.4f,\"corrected\":true}",
        hit,pa.z,pb.z,restored.z);
    return 1;
}

int testPhysics()
{
    auto *models=static_cast<IPhysicsCollision *>(findService(VPHYSICS_COLLISION_INTERFACE_VERSION,nullptr));
    auto *props=static_cast<IPhysicsSurfaceProps *>(findService(VPHYSICS_SURFACEPROPS_INTERFACE_VERSION,nullptr));
    if (!models || !props) return -3;
    const char *paths[]={"scripts/surfaceproperties.txt","scripts/surfaceproperties_portal.txt",
                         "scripts/surfaceproperties_portal2.txt"};
    for (auto path:paths) {
        auto file=files->Open(path,"rb","GAME");
        if (!file) return -4;
        auto size=files->Size(file);
        int n=size<sizeof(input) ? files->Read(input,size,file) : 0;
        files->Close(file);
        if (!n || n!=int(size)) return -5;
        input[n]=0;
        if (props->ParseSurfaceData(path,reinterpret_cast<char *>(input))<=0) return -6;
    }
    int material=props->GetSurfaceIndex("default"), sphere=props->GetSurfaceIndex("sphere2");
    if (material<0 || sphere<0 || props->GetSurfaceIndex("WeightedCube_Bounce")<0) return -7;
    float density=0,friction=0,elasticity=0;
    props->GetPhysicsProperties(sphere,&density,nullptr,&friction,&elasticity);
    if (density!=1000 || friction!=.5f || fabsf(elasticity-1.2f)>.001f) return -8;
    IPhysicsEnvironment *world=physics->CreateEnvironment();
    if (!world) return -9;
    const int status=testSimulation(world,models,material);
    physics->DestroyEnvironment(world);
    return status<=0 ? status : props->SurfacePropCount();
}
}

static bool physicsReady=false;
extern "C" EMSCRIPTEN_KEEPALIVE int check_physics()
{
    if (!physics || !physics->Connect(findService)) return -1;
    if (physics->Init()!=INIT_OK) {physics->Disconnect();return -2;}
    physicsReady=true;
    return testPhysics();
}
