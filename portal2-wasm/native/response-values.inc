// Value types for the campaign's response system. Shared by the game server
// and a stand-alone WASM test against the same headers and utility libraries.
namespace {
void copy_field(char *out,int capacity,const char *first,const char *last) {
    if (!out || capacity<=0) return;
    while (first<last && static_cast<unsigned char>(*first)<=32) ++first;
    while (last>first && static_cast<unsigned char>(last[-1])<=32) --last;
    const size_t available=static_cast<size_t>(last-first);
    const size_t n=available<size_t(capacity)?available:size_t(capacity-1);
    memmove(out,first,n);
    out[n]=0;
}
CUtlSymbolTable &concept_names() {
    static CUtlSymbolTable names(0,64,true);
    return names;
}
}

const char *SplitContext(const char *raw,char *key,int keylen,char *value,int valuelen,
                         float *duration,const char *) {
    if (duration) *duration=0;
    if (key && keylen>0) key[0]=0;
    if (value && valuelen>0) value[0]=0;
    if (!raw) return nullptr;
    const char *end=strchr(raw,',');
    const char *next=end && end[1] ? end+1 : nullptr;
    if (!end) end=raw+strlen(raw);
    const char *sep=static_cast<const char *>(memchr(raw,':',end-raw));
    if (!sep) return next;
    const char *time=static_cast<const char *>(memchr(sep+1,':',end-sep-1));
    copy_field(key,keylen,raw,sep);
    copy_field(value,valuelen,sep+1,time?time:end);
    if (duration && time) {
        char text[48], *tail=nullptr;
        copy_field(text,sizeof(text),time+1,end);
        const float n=strtof(text,&tail);
        if (tail!=text && !*tail && std::isfinite(n) && n>0) *duration=n;
    }
    return next;
}

namespace ResponseRules {
CRR_Concept::CRR_Concept(const char *s) : m_iConcept(concept_names().AddString(s?s:"")) {}
const char *CRR_Concept::GetStringForGenericId(tGenericId id) {
    return id.IsValid()?concept_names().String(id):"";
}
const char *CRR_Concept::GetStringConcept() const { return GetStringForGenericId(m_iConcept); }
bool CRR_Concept::operator==(const char *s) {return s && !Q_stricmp(GetStringConcept(),s);}
CRR_Concept &CRR_Concept::operator=(const char *s) {
    m_iConcept=concept_names().AddString(s?s:"");
    return *this;
}

CUtlSymbolTable CriteriaSet::sm_CriteriaSymbols(0,128,true);
CriteriaSet::CriteriaSet() : m_Lookup(0,8,CritEntry_t::LessFunc),
    m_nNumPrefixedContexts(0),m_bOverrideOnAppend(true) {}
CriteriaSet::CriteriaSet(const CriteriaSet &other) : CriteriaSet() {
    Merge(&other);
    m_bOverrideOnAppend=other.m_bOverrideOnAppend;
}
CriteriaSet::CriteriaSet(const char *name,const char *value) : CriteriaSet() {AppendCriteria(name,value);}
CriteriaSet::CritSymbol_t CriteriaSet::ComputeCriteriaSymbol(const char *s) {
    return s && *s ? sm_CriteriaSymbols.AddString(s) : CritSymbol_t();
}
int CriteriaSet::FindCriterionIndex(CritSymbol_t sym) const {
    if (!sym.IsValid()) return -1;
    CritEntry_t probe;
    probe.criterianame=sym;
    return m_Lookup.Find(probe);
}
int CriteriaSet::FindCriterionIndex(const char *name) const {
    return name && *name ? FindCriterionIndex(sm_CriteriaSymbols.Find(name)) : -1;
}
void CriteriaSet::AppendCriteria(CritSymbol_t name,const char *value,float weight) {
    if (!name.IsValid()) return;
    const int old=FindCriterionIndex(name);
    if (old>=0) {
        if (m_bOverrideOnAppend) {
            m_Lookup[old].SetValue(value);
            m_Lookup[old].weight=weight;
        }
        return;
    }
    CritEntry_t entry;
    entry.criterianame=name;
    entry.SetValue(value);
    entry.weight=weight;
    m_Lookup.Insert(entry);
    if (*SymbolToStr(name)==kAPPLYTOWORLDPREFIX) ++m_nNumPrefixedContexts;
}
void CriteriaSet::AppendCriteria(const char *name,const char *value,float weight) {
    AppendCriteria(ComputeCriteriaSymbol(name),value,weight);
}
void CriteriaSet::AppendCriteria(const char *name,float value,float weight) {
    char text[64];
    Q_snprintf(text,sizeof(text),"%.9g",double(value));
    AppendCriteria(name,text,weight);
}
void CriteriaSet::RemoveCriteria(int slot,bool check) {
    if (!m_Lookup.IsValidIndex(slot)) return;
    if (check && GetName(slot)[0]==kAPPLYTOWORLDPREFIX) --m_nNumPrefixedContexts;
    m_Lookup.RemoveAt(slot);
}
void CriteriaSet::RemoveCriteria(const char *name) {RemoveCriteria(FindCriterionIndex(name),true);}
void CriteriaSet::Reset() {
    m_Lookup.RemoveAll();
    m_nNumPrefixedContexts=0;
    m_bOverrideOnAppend=true;
}
int CriteriaSet::GetCount() const {return m_Lookup.Count();}
CriteriaSet::CritSymbol_t CriteriaSet::GetNameSymbol(int slot) const {
    return m_Lookup.IsValidIndex(slot)?m_Lookup[slot].criterianame:CritSymbol_t();
}
const char *CriteriaSet::GetName(int slot) const {
    return m_Lookup.IsValidIndex(slot)?SymbolToStr(m_Lookup[slot].criterianame):"";
}
const char *CriteriaSet::GetValue(int slot) const {
    return m_Lookup.IsValidIndex(slot)?m_Lookup[slot].value:"";
}
float CriteriaSet::GetWeight(int slot) const {
    return m_Lookup.IsValidIndex(slot)?m_Lookup[slot].weight:0;
}
void CriteriaSet::Describe() const {
    for (int i=Head();i>=0;i=Next(i))
        Msg("%s = %s (%.3g)\n",GetName(i),GetValue(i),double(GetWeight(i)));
}
void CriteriaSet::Merge(const CriteriaSet *other) {
    if (!other || other==this) return;
    for (int i=other->Head();i>=0;i=other->Next(i))
        AppendCriteria(other->GetNameSymbol(i),other->GetValue(i),other->GetWeight(i));
}
void CriteriaSet::Merge(const char *list) {
    char key[128],value[128];
    while (list) {
        list=SplitContext(list,key,sizeof(key),value,sizeof(value),nullptr,nullptr);
        if (key[0] && value[0]) AppendCriteria(key,value);
    }
}
int CriteriaSet::InterceptWorldSetContexts(CriteriaSet *from,CriteriaSet *out) {
    if (!from || !out || from==out) return 0;
    out->Reset();
    if (!from->m_nNumPrefixedContexts) return 0;
    // Collect before removing so tree rebalancing cannot skip a criterion.
    for (int i=from->Head();i>=0;i=from->Next(i)) {
        const char *key=from->GetName(i);
        if (key[0]==kAPPLYTOWORLDPREFIX && key[1])
            out->AppendCriteria(key+1,from->GetValue(i),from->GetWeight(i));
    }
    for (int i=out->Head();i>=0;i=out->Next(i)) {
        char name[256];
        Q_snprintf(name,sizeof(name),"$%s",out->GetName(i));
        from->RemoveCriteria(name);
        Q_snprintf(name,sizeof(name),"world%s",out->GetName(i));
        from->AppendCriteria(name,out->GetValue(i),out->GetWeight(i));
    }
    return out->GetCount();
}
} // namespace ResponseRules
