// Inventory with the server's tokenizer and registered factories. Do not
// construct entities before the simulation, model cache and physics exist.
extern "C" EMSCRIPTEN_KEEPALIVE int portal2_entity_classes(const char *data,char *output,int capacity) {
    auto *registry=EntityFactoryDictionary();
    if(!registry || !data || !output) return -1;
    char token[MAPKEY_MAXLENGTH],name[MAPKEY_MAXLENGTH];
    int written=0;
    while(data) {
        data=MapEntity_ParseToken(data,token);
        if(!data) break;
        if(strcmp(token,"{") || !MapEntity_ExtractValue(data,"classname",name)) return -2;
        int n=V_strlen(name);
        if(n<1 || written+n+2>capacity) return -3;
        output[written++]=registry->FindFactory(name) ? '+' : '-';
        memcpy(output+written,name,n);
        written+=n;
        output[written++]='\n';
        data=MapEntity_SkipToNextEntity(data,token);
    }
    return written;
}

#include "server-room.inc"
