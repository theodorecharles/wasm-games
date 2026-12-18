// Check local Source world collision against the IVP compact surface ABI.
// Reject invalid offsets before handing trusted local solids to the legacy walker.
#include <ivp_physics.hxx>
#include <ivp_compact_ledge.hxx>
#include <ivp_compact_surface.hxx>
#include <ivp_compact_ledge_solver.hxx>
#include <ivp_surman_polygon.hxx>
#include <ivp_ball.hxx>
#include <ivp_polygon.hxx>
#include <ivp_templates.hxx>
#include <ivp_material.hxx>
#include <cmath>
#include <cstdint>
#include <cstring>

using Node = IVP_Compact_Ledgetree_Node;
using Surface = IVP_Compact_Surface;
using Ledge = IVP_Compact_Ledge;
static_assert(sizeof(Node)==28 && sizeof(Surface)==48 && sizeof(Ledge)==16, "IVP layout");

struct Bounds {
    const unsigned char *base;
    int bytes;
    int budget;
    int triangles;

    bool valid(int64_t off, int len) const {
        return off >= int(sizeof(Surface)) && off <= bytes-len && off%4 == 0;
    }

    bool tree(int64_t offset, int depth) {
        if (depth > 96 || --budget < 0 || !valid(offset,sizeof(Node))) return false;
        auto node = reinterpret_cast<const Node *>(base+offset);
        if (!node->is_terminal()) {
            if (node->offset_right_node <= int(sizeof(Node))) return false;
            return tree(offset+sizeof(Node),depth+1) && tree(offset+node->offset_right_node,depth+1);
        }
        const int64_t at = offset + node->offset_compact_ledge;
        if (!valid(at,sizeof(Ledge))) return false;
        auto ledge = reinterpret_cast<const Ledge *>(base+at);
        const int n = ledge->get_n_triangles();
        if (n < 1 || n > 4096 || (triangles+=n)>bytes/16 ||
            !valid(at+sizeof(Ledge),n*sizeof(IVP_Compact_Triangle))) return false;
        int32_t delta;
        std::memcpy(&delta,base+at,4);
        const int64_t points = at + delta;
        if (!valid(points,16)) return false;
        for (int i=0; i<n; ++i) {
            auto triangle = ledge->get_first_triangle()+i;
            for (int j=0; j<3; ++j) {
                int index=triangle->get_edge(j)->get_start_point_index();
                if (!valid(points+16*index,16)) return false;
            }
        }
        return true;
    }
};

// Convert IVP meters to Source coordinates, then project the vertical ray onto
// each triangle. Output the nearest hit below the eye and diagnostic counts.
extern "C" int floor_probe(const unsigned char *data, int bytes, float x, float y, float eye, float *out) {
    if (!data || bytes < 48 || bytes > 8388608 || uintptr_t(data)%16) return -1;
    const auto surface=reinterpret_cast<const Surface *>(data);
    Bounds bounds{data,bytes,bytes/28,0};
    if (surface->get_size()!=bytes || !bounds.tree(surface->offset_ledgetree_root,0)) return -2;
    IVP_U_BigVector<IVP_Compact_Ledge> ledges;
    IVP_Compact_Ledge_Solver::get_all_ledges(surface,&ledges);
    double best = -1.e9;
    for (int i=0; i<ledges.len(); ++i) {
        auto ledge=ledges.element_at(i);
        for (int j=0; j<ledge->get_n_triangles(); ++j) {
            const auto tri=ledge->get_first_triangle()+j;
            double px[3],py[3],pz[3];
            for (int v=0; v<3; ++v) {
                const auto p=ledge->get_point_array()[tri->get_edge(v)->get_start_point_index()].k;
                px[v]=p[0]/0.0254-x; py[v]=p[2]/0.0254-y; pz[v]=-p[1]/0.0254;
                if (!std::isfinite(px[v]+py[v]+pz[v])) return -3;
            }
            const double a=px[1]*py[2]-px[2]*py[1], b=px[2]*py[0]-px[0]*py[2],
                         c=px[0]*py[1]-px[1]*py[0], d=a+b+c;
            if (std::abs(d)<1.e-6 || a/d < -1.e-6 || b/d < -1.e-6 || c/d < -1.e-6) continue;
            double z=(a*pz[0]+b*pz[1]+c*pz[2])/d;
            if (z <= eye && z > best) best=z;
        }
    }
    out[0]=best;
    out[1]=ledges.len();
    out[2]=bounds.triangles;
    return 0;
}

// A single instrumented body tests the real collision solver against one
// installed static surface. This is independent of the player controller.
extern "C" int drop_probe(const unsigned char *data, int bytes, float x, float y, float z, float *height) {
    float check[3];
    if (floor_probe(data,bytes,x,y,z,check) || check[0] < -1.e8f) return -1;
    IVP_Application_Environment options;
    auto manager=IVP_Environment_Manager::get_environment_manager();
    auto env=manager->create_environment(&options,"local-test",0);
    if (!env) return -2;
    IVP_U_Point gravity,origin,center;
    gravity.set(0,600*0.0254,0);
    env->set_gravity(&gravity);
    origin.set_to_zero();
    center.set(x*0.0254,-z*0.0254,y*0.0254);
    IVP_U_Quat rotation;
    rotation.init();
    IVP_SurfaceManager_Polygon world(reinterpret_cast<const Surface *>(data));
    IVP_Template_Real_Object stationary,moving;
    IVP_Material_Simple material(0.5,0.0);
    stationary.material=moving.material=&material;
    stationary.physical_unmoveable=IVP_TRUE;
    auto room=env->create_polygon(&world,&stationary,&rotation,&origin);
    room->enable_collision_detection();
    IVP_Template_Ball shape;
    shape.radius=4*0.0254f;
    auto ball=env->create_ball(&shape,&moving,&rotation,&center);
    ball->enable_collision_detection();
    ball->ensure_in_simulation();
    IVP_U_Matrix transform;
    for (int i=0;i<180;++i) {
        env->simulate_dtime(1.0/60);
        ball->get_m_world_f_object_AT(&transform);
        height[i]=-transform.get_position()->k[1]/0.0254;
    }
    ball->delete_silently();
    room->delete_silently();
    delete env;
    return 0;
}
