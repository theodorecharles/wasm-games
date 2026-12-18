IVPhysicsKeyParser *CPhysicsCollision::VPhysicsKeyParserCreate(vcollide_t *data) {
    if(!data || data->isPacked) return nullptr;
    return CreateVPhysicsKeyParser(data->pKeyValues ? data->pKeyValues : "");
}

float CPhysicsCollision::CollideGetRadius(const CPhysCollide *shape) {
    if(!shape) return 0;
    if(auto *compact=shape->GetCompactSurface()) return ConvertDistanceToHL(compact->upper_limit_radius);
    float radius=shape->GetSphereRadius();
    if(radius>0) return radius;
    Vector low,high;
    CollideGetAABB(&low,&high,shape,vec3_origin,vec3_angle);
    const Vector center=shape->GetMassCenter();
    Vector extent;
    for(int i=0;i<3;i++) extent[i]=MAX(fabsf(low[i]-center[i]),fabsf(high[i]-center[i]));
    return extent.Length();
}

void *CPhysicsCollision::VCollideAllocUserData(vcollide_t *data,size_t bytes) {
    if(!data || !bytes) return nullptr;
    auto *cache=new unsigned char[bytes]();
    VCollideFreeUserData(data);
    data->pUserData=cache;
    return cache;
}

void CPhysicsCollision::VCollideFreeUserData(vcollide_t *data) {
    if(!data) return;
    delete[] static_cast<unsigned char *>(data->pUserData);
    data->pUserData=nullptr;
}

void CPhysicsCollision::VCollideCheck(vcollide_t *data,const char *name) {
    const char *label=name ? name : "(unnamed)";
    if(!data || (data->solidCount && !data->solids) || (data->descSize && !data->pKeyValues)) {
        Warning("Invalid collision data for %s\n",label);
        return;
    }
    for(int i=0;i<data->solidCount;i++) {
        auto *shape=data->solids[i];
        if(!shape || !shape->GetMassCenter().IsValid() || !IsFinite(CollideGetRadius(shape)))
            Warning("Invalid collision solid %d in %s\n",i,label);
    }
}

bool CPhysicsCollision::TraceBoxAA(const Ray_t &ray,const CPhysCollide *shape,trace_t *trace) {
    if(!shape || !trace) return false;
    TraceBox(ray,shape,vec3_origin,vec3_angle,trace);
    return trace->DidHit();
}
