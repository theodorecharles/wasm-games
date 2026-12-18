// The installed talker files use named, required criteria and groups of
// scenes. Keep the engine's response groups for its precache and save paths.
namespace ResponseRules {
namespace {
bool same_text(const char *a,const char *b) {return !Q_stricmp(a,b);}
bool number_value(const char *text,float &out) {
    if (!text || !*text) return false;
    char *last=nullptr;
    out=strtof(text,&last);
    return last && !*last && std::isfinite(out);
}
bool satisfies(const char *actual,const char *expected) {
    if (!expected) return false;
    if (*expected=='<' || *expected=='>') {
        const bool inclusive=expected[1]=='=';
        float a,b;
        if (!number_value(actual,a) || !number_value(expected+1+inclusive,b)) return false;
        if (*expected=='<') return inclusive ? a<=b : a<b;
        return inclusive ? a>=b : a>b;
    }
    const bool inverse=expected[0]=='!' && expected[1]=='=';
    if (inverse) expected+=2;
    float a,b;
    const bool match=number_value(actual,a) && number_value(expected,b) ? a==b : same_text(actual,expected);
    return inverse?!match:match;
}
}

// The four campaign scripts share rule names, scene names and follow-up
// parameters. Intern their stable string values across resets and reloads.
const char *ResponseCopyString(const char *text) {
    static CStringPool pool(StringPoolCaseSensitive);
    return text ? pool.Allocate(text) : nullptr;
}
Matcher::Matcher() : maxval(0),minval(0),valid(false),isnumeric(false),notequal(false),
    usemin(false),minequals(false),usemax(false),maxequals(false) {}
Criteria::Criteria() : value(nullptr),required(true) {weight.SetFloat(1);}
Criteria::Criteria(const Criteria &other) : Criteria() {*this=other;}
Criteria &Criteria::operator=(const Criteria &other) {
    if(this==&other) return *this;
    nameSym=other.nameSym; value=other.value; weight=other.weight;
    required=other.required; matcher=other.matcher;
    subcriteria.RemoveAll();
    for(int i=0;i<other.subcriteria.Count();++i) subcriteria.AddToTail(other.subcriteria[i]);
    return *this;
}
Criteria::~Criteria()=default;
ParserResponse::ParserResponse() : value(nullptr),depletioncount(0),type(RESPONSE_SCENE),first(false),last(false) {
    weight.SetFloat(1);
}
ParserResponse::~ParserResponse()=default;
ParserResponse::ParserResponse(const ParserResponse &other)=default;
ParserResponse &ParserResponse::operator=(const ParserResponse &other)=default;
Rule::Rule() : m_szContext(nullptr),m_nForceWeight(0),m_bApplyContextToWorld(false),
    m_bMatchOnce(false),m_bEnabled(true) {}
Rule::~Rule()=default;
ResponseRulePartition::ResponseRulePartition()=default;
ResponseRulePartition::~ResponseRulePartition() {RemoveAll();}
void ResponseRulePartition::RemoveAll() {
    for(auto &dict:m_RuleParts) {
        for(int i=0;i<dict.Count();++i) delete dict[i];
        dict.RemoveAll();
    }
}
int ResponseRulePartition::Count() {
    int count=0;
    for(auto &dict:m_RuleParts) count+=dict.Count();
    return count;
}
const char *ResponseRulePartition::GetElementName(const tIndex &i) const {
    return IsValid(i) ? m_RuleParts[BucketFromIdx(i)].GetElementName(PartFromIdx(i)) : "";
}
// The campaign has only 69 rules. A single ordered list also lets custom
// criteria without a speaker or concept participate in the same search.
ResponseRulePartition::tRuleDict &ResponseRulePartition::GetDictForRule(CResponseSystem *,Rule *) {
    return m_RuleParts[0];
}
CResponseSystem::CResponseSystem() : m_pParseRuleName(nullptr),m_bParseRuleValid(false),
    m_bUnget(false),m_bCustomManagable(false) {token[0]=0;}
CResponseSystem::~CResponseSystem() {Clear();}
void CResponseSystem::Clear() {
    m_RulePartitions.RemoveAll();
    m_Responses.RemoveAll();
    m_Criteria.RemoveAll();
    m_IncludedFiles.FreeAll();
    m_bUnget=false;
}
void CResponseSystem::ResetResponseGroups() {
    for(int i=0;i<m_Responses.Count();++i) m_Responses[i].Reset();
}
void CResponseSystem::DumpRules() {
    for(auto i=m_RulePartitions.First();m_RulePartitions.IsValid(i);i=m_RulePartitions.Next(i))
        Msg("%s (%d conditions)\n",m_RulePartitions.GetElementName(i),m_RulePartitions[i].m_Criteria.Count());
}

namespace {
int fields(char *line,char **args,int maxArgs) {
    int n=0;
    while(*line) {
        while(*line && static_cast<unsigned char>(*line)<=32) ++line;
        if(!*line || (line[0]=='/' && line[1]=='/')) break;
        if(n==maxArgs) return -1;
        if(*line=='"') {
            args[n++]=++line;
            while(*line && *line!='"') ++line;
            if(!*line) return -1;
        } else {
            args[n++]=line;
            while(static_cast<unsigned char>(*line)>32) ++line;
        }
        if(*line) *line++=0;
    }
    return n;
}
struct TalkerReader {
    CResponseSystem *owner;
    CUtlDict<ResponseGroup,short> &responses;
    CUtlDict<Criteria,short> &criteria;
    ResponseRulePartition &rules;
    CStringPool &visited;
    unsigned fileCount=0;
    bool read(const char *name) {
        if(!name || strncmp(name,"scripts/talker/",15)) return false;
        const char *leaf=name+15;
        if(!*leaf || strchr(leaf,'/') || strchr(leaf,'\\') || strstr(leaf,"..")) return false;
        if(visited.Find(name)) return true;
        if(++fileCount>32) return false;
        visited.Allocate(name);
        CUtlVector<char> buffer;
        if(!read_talker(name,buffer) || !buffer.Count() || buffer.Tail()!=0) return false;
        ResponseGroup *group=nullptr;
        Rule *rule=nullptr;
        bool opened=false;
        char *cursor=buffer.Base();
        int line=0;
        while(cursor && *cursor) {
            char *row=cursor;
            cursor=strchr(row,'\n');
            if(cursor) *cursor++=0;
            ++line;
            char *a[20];
            const int n=fields(row,a,20);
            if(!n) continue;
            if(n<0) return false;
            const char *op=a[0];
            if(n==1 && same_text(op,"{")) {
                if(opened || (!rule && !group)) return false;
                opened=true;
            } else if(n==1 && same_text(op,"}")) {
                if(!opened || (rule && (!rule->m_Criteria.Count() || !rule->m_Responses.Count()))) return false;
                group=nullptr; rule=nullptr; opened=false;
            } else if(!opened && !rule && n==2 && same_text(op,"#include")) {
                char nested[256];
                if(strlen(a[1])>235) return false;
                Q_snprintf(nested,sizeof(nested),"scripts/%s",a[1]);
                if(!read(nested)) return false;
            } else if(!opened && !rule && n==5 && same_text(op,"criterion") && same_text(a[4],"required")) {
                if(criteria.Count()>=2048 || criteria.Find(a[1])!=criteria.InvalidIndex()) return false;
                Criteria &test=criteria[criteria.Insert(a[1])];
                // Comparisons can be written on the key or on the value.
                char expression[256];
                char *suffix=strpbrk(a[2],"<>");
                if(strlen(a[3])>240 || (suffix && strlen(suffix)>2)) return false;
                Q_snprintf(expression,sizeof(expression),"%s%s",suffix?suffix:"",a[3]);
                if(suffix) *suffix=0;
                test.nameSym=CriteriaSet::ComputeCriteriaSymbol(a[2]);
                test.value=ResponseCopyString(expression);
            } else if(!opened && !rule && n==2 && same_text(op,"response")) {
                if(responses.Count()>=2048 || responses.Find(a[1])!=responses.InvalidIndex()) return false;
                group=&responses[responses.Insert(a[1])];
            } else if(!opened && !rule && n==2 && same_text(op,"rule")) {
                auto &dict=rules.GetDictForRule(owner,nullptr);
                if(dict.Count()>=2048 || dict.Find(a[1])!=dict.InvalidIndex()) return false;
                group=nullptr;
                rule=new Rule;
                dict.Insert(a[1],rule);
            } else if(opened && group && same_text(op,"scene") && (n==2 || n==7)) {
                if(group->group.Count()>=255 || strlen(a[1])>=CRR_Response::MAX_RESPONSE_NAME) return false;
                auto &scene=group->group[group->group.AddToTail()];
                scene.value=ResponseCopyString(a[1]);
                if(n==7) {
                    auto &follow=scene.m_followup;
                    if(!same_text(a[2],"then") || !number_value(a[6],follow.followup_delay)) return false;
                    follow.followup_target=ResponseCopyString(a[3]);
                    follow.followup_concept=ResponseCopyString(a[4]);
                    follow.followup_contexts=ResponseCopyString(a[5]);
                }
            } else if(opened && rule && n>=2 && same_text(op,"criteria")) {
                for(int k=1;k<n;++k) {
                    const int index=criteria.Find(a[k]);
                    if(index<0) return false;
                    rule->m_Criteria.AddToTail(index);
                }
            } else if(opened && rule && n==2 && same_text(op,"response")) {
                const int index=responses.Find(a[1]);
                if(index<0) return false;
                rule->m_Responses.AddToTail(index);
            } else {
                Warning("Unsupported talker declaration in %s at line %d\n",name,line);
                return false;
            }
        }
        return !opened && !rule;
    }
};
void select_scene(CRR_Response &out,ParserResponse &item,const char *rule) {
    ResponseParams params=item.params;
    if(item.m_followup.IsValid()) params.m_pFollowup=&item.m_followup;
    out.Init(item.GetType(),item.value,params,rule,nullptr,false);
}
}
void CResponseSystem::LoadRuleSet(const char *file) {
    Clear();
    TalkerReader reader{this,m_Responses,m_Criteria,m_RulePartitions,m_IncludedFiles};
    if(!reader.read(file)) {
        Warning("Failed to load campaign responses from %s\n",file?file:"(null)");
        Clear();
    }
}
void CResponseSystem::GetAllResponses(CUtlVector<CRR_Response> *out) {
    if(!out) return;
    out->RemoveAll();
    for(int i=0;i<m_Responses.Count();++i) {
        auto &scenes=m_Responses[i].group;
        for(int j=0;j<scenes.Count();++j)
            select_scene((*out)[out->AddToTail()],scenes[j],m_Responses.GetElementName(i));
    }
}
bool CResponseSystem::FindBestResponse(const CriteriaSet &set,CRR_Response &out,IResponseFilter *filter) {
    out.Invalidate();
    float best=-1;
    int chosen=-1;
    const char *label=nullptr;
    CUtlVector<int> options;
    for(auto i=m_RulePartitions.First();m_RulePartitions.IsValid(i);i=m_RulePartitions.Next(i)) {
        Rule &rule=m_RulePartitions[i];
        if(!rule.IsEnabled()) continue;
        float score=0;
        bool matches=true;
        for(int j=0;j<rule.m_Criteria.Count();++j) {
            Criteria &condition=m_Criteria[rule.m_Criteria[j]];
            const int index=set.FindCriterionIndex(condition.nameSym);
            if(!satisfies(set.GetValue(index),condition.value)) {matches=false;break;}
            score+=condition.weight.GetFloat()*(index>=0?set.GetWeight(index):1);
        }
        if(!matches || best>=score) continue;
        for(int j=0;j<rule.m_Responses.Count();++j) {
            const int index=rule.m_Responses[j];
            ResponseGroup &group=m_Responses[index];
            if(!group.IsEnabled()) continue;
            CUtlVector<int> eligible;
            for(int k=0;k<group.group.Count();++k) {
                auto &scene=group.group[k];
                if(!filter || filter->IsValidResponse(scene.GetType(),scene.value)) eligible.AddToTail(k);
            }
            if(!eligible.Count()) continue;
            chosen=index;best=score;
            label=m_RulePartitions.GetElementName(i);
            options.Swap(eligible);
            break;
        }
    }
    if(chosen<0) return false;
    auto &group=m_Responses[chosen];
    CUtlVector<int> unused;
    for(int i=0;i<options.Count();++i) {
        const int k=options[i];
        if(group.group[k].depletioncount!=group.m_nDepletionCount) unused.AddToTail(k);
    }
    if(!unused.Count()) {
        if(group.IsNoRepeat()) return false;
        group.Reset();
        unused.Swap(options);
    }
    const int slot=unused[unused.Count()==1?0:RandomInt(0,unused.Count()-1)];
    auto &item=group.group[slot];
    item.m_followup.SetFired(false);
    select_scene(out,item,label);
    out.SetMatchScore(best);
    group.MarkResponseUsed(slot);
    return true;
}
} // namespace ResponseRules
