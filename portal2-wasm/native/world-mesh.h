#pragma once

// Shared POD layout between the map loader and the worker's graphics module.
// Limit the initial upload to one room. Vertices and textures never leave the browser.
struct RoomVertex {
    float xyz[3], uv[2], light[2], ambient[3], normal[3];
};
struct RoomFace {
    int start, count, material;
    int x, y, width, height;
    bool directional;
    int instance; // -1 for world surfaces
};
struct RoomInstance {
    char path[128];
    float pos[3],angles[3],ambient[6][3],illumination[3];
    int skin,brush;
    bool near(const float *eye) const {
        float dx=pos[0]-eye[0],dy=pos[1]-eye[1],dz=pos[2]-eye[2];
        return dx*dx+dy*dy < 360*360 && dz>=-128 && dz<=56;
    }
};
struct SurfaceLight {
    float pos[3],normal[3],intensity[3],radius;
};
struct RoomMesh {
    enum { Atlas=512, MaxPoints=196608, MaxFaces=8192, MaxMaterials=128 };
    int points, faces, materials, samples, props, animated, instances, brushes;
    RoomInstance actors[64];
    int lights;
    SurfaceLight emitters[64];
    RoomVertex vertices[MaxPoints];
    RoomFace draws[MaxFaces];
    char names[MaxMaterials][128];
    float lighting[Atlas*Atlas][4];
    // Preserve the three directional RGBExp32 planes without expanding them in memory.
    unsigned char bump[3][Atlas*Atlas][4];
};
