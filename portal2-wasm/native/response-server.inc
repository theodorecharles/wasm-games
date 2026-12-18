#include "response-values.inc"
#include "response-output.inc"
ConVar rr_debugresponses("rr_debugresponses","0",FCVAR_NONE,"Response matching diagnostics");
namespace ResponseRules {
IEngineEmulator *IEngineEmulator::Get() {return s_pSingleton;}
void CriteriaSet::WriteToEntity(CBaseEntity *entity) {
    if (!entity) return;
    for (int slot=Head();slot>=0;slot=Next(slot)) entity->AddContext(GetName(slot),GetValue(slot),0);
}
}
static bool read_talker(const char *name,CUtlVector<char> &data) {
    auto *host=ResponseRules::IEngineEmulator::Get();
    if (!host) return false;
    int length=0;
    byte *bytes=host->LoadFileForMe(name,&length);
    if (!bytes) return false;
    if (length>0 && length<=1024*1024) {
        data.SetCount(length+1);
        memcpy(data.Base(),bytes,length);
        data[length]=0;
    }
    host->FreeFile(bytes);
    return data.Count()>0;
}
#include "response-rules.inc"
