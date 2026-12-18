// Test only the response value types. No entity, host or choice engine needed.
#include "tier0/platform.h"
#include "tier1/strtools.h"
#include "tier1/utlvector.h"
#include "string_t.h"
#include "mathlib/mathlib.h"
#include <cstdio>
#include <cmath>
#include <cstring>
class CBaseEntity;
#include "responserules/response_types.h"
#include "tier1/stringpool.h"
#include "tier1/utlmap.h"
#include "vstdlib/random.h"
#include "responserules/response_types_internal.h"
#include "response-values.inc"
#include "response-output.inc"
static bool read_talker(const char *name, CUtlVector<char> &data) {
    FILE *file=fopen(name,"rb");
    if (!file) return false;
    fseek(file,0,SEEK_END);
    const long bytes=ftell(file);
    rewind(file);
    data.SetCount(bytes+1);
    const long got=fread(data.Base(),1,bytes,file);
    fclose(file);
    data[bytes]=0;
    return got==bytes;
}
#include "response-rules.inc"

class TalkerTest : public ResponseRules::CResponseSystem {
public:
    const char *GetScriptFile() override {return "scripts/talker/response_rules.txt";}
    void PrecacheResponses(bool enabled) override {if(enabled) LoadRuleSet(GetScriptFile());}
    void Release() override {Clear();}
    int ruleCount() {return m_RulePartitions.Count();}
    int conditionCount() {return m_Criteria.Count();}
};
struct NoScenes : ResponseRules::IResponseFilter {
    bool IsValidResponse(ResponseRules::ResponseType_t,const char *) override {return false;}
};

#define CHECK(expr) do {if (!(expr)) {printf("FAIL line %d: %s\n",__LINE__,#expr);return 1;}} while(0)
int main() {
    using namespace ResponseRules;
    char key[12],value[8];
    float time=0;
    const char *list=" phase : awake :2.5,flag:yes,bad,b:longerthanbuffer:NaN";
    const char *next=SplitContext(list,key,sizeof(key),value,sizeof(value),&time,list);
    CHECK(!strcmp(key,"phase") && !strcmp(value,"awake") && time==2.5f);
    next=SplitContext(next,key,sizeof(key),value,sizeof(value),&time,list);
    CHECK(!strcmp(key,"flag") && !strcmp(value,"yes") && time==0);
    next=SplitContext(next,key,sizeof(key),value,sizeof(value),&time,list);
    CHECK(!*key && !*value && next);
    CHECK(!SplitContext(next,key,sizeof(key),value,sizeof(value),&time,list));
    CHECK(!strcmp(value,"longert") && time==0);
    CRR_Concept event("arrived");
    CHECK(event=="ARRIVED");
    CriteriaSet state("concept",event.GetStringConcept()), pending;
    state.Merge("area:hall,$counter:3,$gate:open,actor:visitor");
    CHECK(state.GetCount()==5);
    state.OverrideOnAppend(false);
    state.AppendCriteria("area","other");
    CHECK(!strcmp(state.GetValue(state.FindCriterionIndex("AREA")),"hall"));
    state.OverrideOnAppend(true);
    state.AppendCriteria("counter",1.5f,2);
    CriteriaSet copy(state);
    state.Reset();
    CHECK(!state.GetCount() && copy.GetCount()==6);
    CHECK(copy.GetWeight(copy.FindCriterionIndex("counter"))==2);
    CHECK(CriteriaSet::InterceptWorldSetContexts(&copy,&pending)==2);
    CHECK(!strcmp(pending.GetValue(pending.FindCriterionIndex("gate")),"open"));
    CHECK(!strcmp(copy.GetValue(copy.FindCriterionIndex("worldcounter")),"3"));
    CHECK(copy.FindCriterionIndex("$gate")==-1);
    copy.RemoveCriteria("area");
    int count=0;
    for(int i=copy.Head();copy.IsValidIndex(i);i=copy.Next(i)) ++count;
    CHECK(count==5 && count==copy.GetCount());
    CHECK(!CriteriaSet::InterceptWorldSetContexts(&copy,&pending) && !pending.GetCount());
    ResponseParams params;
    params.flags=ResponseParams::RG_SPEAKONCE|ResponseParams::RG_ODDS;
    params.odds=65;
    CRR_Response chosen;
    chosen.Init(RESPONSE_SCENE,"test.scene",params,"test_rule","seen:1",true);
    chosen.SetMatchScore(2.5f);
    CRR_Response saved(chosen);
    chosen.Invalidate();
    CHECK(chosen.IsEmpty() && !chosen.GetContext());
    CHECK(saved.GetSpeakOnce() && saved.GetOdds()==65 && saved.GetMatchScore()==2.5f);
    CHECK(!strcmp(saved.GetContext(),"seen:1") && saved.IsApplyContextToWorld());
    saved.SetContext(saved.GetContext());
    CHECK(!strcmp(saved.GetContext(),"seen:1"));
    puts("PASS dialogue contexts, numeric criteria, copy, override, world writeback selection, sparse removal and response state");
    TalkerTest test;
    for(int pass=0;pass<2;++pass) {
        test.PrecacheResponses(true);
        CHECK(test.ruleCount()==69 && test.conditionCount()==51);
        CUtlVector<CRR_Response> catalog;
        test.GetAllResponses(&catalog);
        CHECK(catalog.Count()==71);
        int followups=0;
        for(int i=0;i<catalog.Count();++i) {
            CHECK(catalog[i].GetType()==RESPONSE_SCENE && !catalog[i].IsEmpty());
            if(catalog[i].GetParams()->m_pFollowup) ++followups;
        }
        CHECK(followups==12);
        CriteriaSet gesture("concept","TLK_PLAYER_TAUNT");
        CHECK(!test.FindBestResponse(gesture,chosen));
        gesture.Merge("is_ballbot:1,force_taunt:highFive,taunt_partner:0");
        CHECK(test.FindBestResponse(gesture,chosen));
        CHECK(strstr(chosen.m_szResponseName,"initiate"));
        CHECK(chosen.GetParams()->m_pFollowup && !strcmp(chosen.GetParams()->m_pFollowup->followup_concept,"teamtaunt_idle"));
        gesture.AppendCriteria("taunt_partner","1");
        CHECK(test.FindBestResponse(gesture,chosen));
        CHECK(!chosen.GetParams()->m_pFollowup && strstr(chosen.m_szResponseName,"success"));
        gesture.RemoveCriteria("is_ballbot");
        gesture.AppendCriteria("is_eggbot","1");
        CHECK(test.FindBestResponse(gesture,chosen) && strstr(chosen.m_szResponseName,"eggbot"));
        NoScenes reject;
        CHECK(!test.FindBestResponse(gesture,chosen,&reject) && chosen.IsEmpty());
    }
    test.Release();
    CHECK(test.ruleCount()==0 && test.conditionCount()==0);
    puts("PASS 51 criteria, 69 rules, 71 scenes, 12 follow-ups, both co-op roles, partner state, filter and reload");
    return 0;
}
