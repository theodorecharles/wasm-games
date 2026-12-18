// A material's numeric index depends on the order that surface files were
// loaded. Persist the stable name, including reserved surface aliases.
ISaveRestoreOps *CPhysicsSurfaceProps::GetMaterialIndexDataOps() const {
    class MaterialOps final : public ISaveRestoreOps {
        static int &index(const SaveRestoreFieldInfo_t &field) {
            return *static_cast<int *>(field.pField);
        }
    public:
        void Save(const SaveRestoreFieldInfo_t &field, ISave *out) override {
            int value=index(field);
            const char *name=nullptr;
            if(value>=0) name=g_SurfaceDatabase.IsReservedMaterialIndex(value) ?
                g_SurfaceDatabase.GetReservedMaterialName(value) : g_SurfaceDatabase.GetPropName(value);
            out->WriteString(name ? name : "");
        }
        void Restore(const SaveRestoreFieldInfo_t &field, IRestore *in) override {
            char name[256]={};
            in->ReadString(name,sizeof(name),0);
            Parse(field,name);
        }
        bool IsEmpty(const SaveRestoreFieldInfo_t &field) override {return index(field)<0;}
        void MakeEmpty(const SaveRestoreFieldInfo_t &field) override {index(field)=-1;}
        bool Parse(const SaveRestoreFieldInfo_t &field,const char *text) override {
            index(field)=text && *text ? g_SurfaceDatabase.GetSurfaceIndex(text) : -1;
            return index(field)>=0;
        }
    };
    static MaterialOps ops;
    return &ops;
}
