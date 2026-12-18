#include "vphysics/collision_set.h"
namespace {
struct PhysicsKeys : IVPhysicsKeyHandler {
    IVPhysicsKeyHandler *fallback;
    explicit PhysicsKeys(IVPhysicsKeyHandler *handler):fallback(handler) {}
    void SetDefaults(void *data) override {
        if(fallback) fallback->SetDefaults(data);
    }
    void ParseKeyValue(void *data,const char *key,const char *value) override {
        if(fallback) fallback->ParseKeyValue(data,key,value);
    }
};
struct RuleKeys final : PhysicsKeys {
    using PhysicsKeys::PhysicsKeys;
    void ParseKeyValue(void *data,const char *key,const char *value) override {
        auto &rules=*static_cast<ragdollcollisionrules_t *>(data);
        if(!V_stricmp(key,"selfcollisions")) rules.bSelfCollisions=atoi(value)!=0;
        else if(!V_stricmp(key,"collisionpair")) {
            int a=-1,b=-1;
            if(rules.bSelfCollisions && rules.pCollisionSet && sscanf(value,"%d ,%d",&a,&b)==2 &&
               a>=0 && a<32 && b>=0 && b<32) rules.pCollisionSet->EnableCollisions(a,b);
        } else PhysicsKeys::ParseKeyValue(data,key,value);
    }
};
struct FrictionKeys final : PhysicsKeys {
    using PhysicsKeys::PhysicsKeys;
    void ParseKeyValue(void *data,const char *key,const char *value) override {
        auto &f=*static_cast<ragdollanimatedfriction_t *>(data);
        if(!V_stricmp(key,"animfrictionmin")) f.minFriction=atof(value);
        else if(!V_stricmp(key,"animfrictionmax")) f.maxFriction=atof(value);
        else if(!V_stricmp(key,"animfrictiontimein")) f.timeIn=atof(value);
        else if(!V_stricmp(key,"animfrictiontimeout")) f.timeOut=atof(value);
        else if(!V_stricmp(key,"animfrictiontimehold")) f.timeHold=atof(value);
        else PhysicsKeys::ParseKeyValue(data,key,value);
    }
};
}
void CVPhysicsParse::ParseCollisionRules(ragdollcollisionrules_t *rules,IVPhysicsKeyHandler *handler) {
    RuleKeys keys(handler);
    ParseCustom(rules,&keys);
}
void CVPhysicsParse::ParseRagdollAnimatedFriction(ragdollanimatedfriction_t *friction,IVPhysicsKeyHandler *handler) {
    FrictionKeys keys(handler);
    ParseCustom(friction,&keys);
}
