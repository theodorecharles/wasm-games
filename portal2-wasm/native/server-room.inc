#include "world-mesh.h"

extern "C" EMSCRIPTEN_KEEPALIVE int portal2_room_entities(const char *data,const float *eye,RoomMesh *mesh) {
    char token[MAPKEY_MAXLENGTH],value[MAPKEY_MAXLENGTH];
    if (!mesh || !data || !eye) return -1;
    mesh->instances=0;
    while ((data=MapEntity_ParseToken(data,token))!=nullptr) {
        if (strcmp(token,"{") || !MapEntity_ExtractValue(data,"classname",value)) return -2;
        const bool brush=!V_stricmp(value,"func_illusionary");
        if (brush || !V_stricmp(value,"prop_dynamic") || !V_stricmp(value,"prop_dynamic_override")) {
            RoomInstance obj={};
            if (MapEntity_ExtractValue(data,"origin",value) &&
                sscanf(value,"%f %f %f",obj.pos,obj.pos+1,obj.pos+2)==3 && obj.near(eye) &&
                (!MapEntity_ExtractValue(data,"StartDisabled",value) || !atoi(value)) &&
                MapEntity_ExtractValue(data,"model",value)) {
                if (brush) {
                    if (value[0]!='*' || (obj.brush=atoi(value+1))<=0) return -3;
                } else {
                    if (strlen(value)>=sizeof(obj.path)) return -4;
                    V_strncpy(obj.path,value,sizeof(obj.path));
                }
                if (MapEntity_ExtractValue(data,"angles",value))
                    sscanf(value,"%f %f %f",obj.angles,obj.angles+1,obj.angles+2);
                if (MapEntity_ExtractValue(data,"skin",value)) obj.skin=atoi(value);
                if (mesh->instances>=64) return -5;
                mesh->actors[mesh->instances++]=obj;
            }
        }
        data=MapEntity_SkipToNextEntity(data,token);
        if (!data) break;
    }
    return mesh->instances;
}
