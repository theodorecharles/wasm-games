#pragma once

#include <cstddef>
#include <cstdint>

#ifdef __cplusplus
extern "C" {
#endif

int lith_host_init(const char *data_dir);
void lith_host_shutdown(void);
int lith_host_state(void);
int lith_host_new_game(void);
int lith_host_confirm(void);
void lith_host_menu_move(int delta);
int lith_host_menu_point(int x, int y);
void lith_host_set_save_path(const char *path);
int lith_host_texture_count(void);
int lith_host_level_count(void);
int lith_host_save_serial(void);
void lith_host_back(void);
void lith_host_tick(float dt);
void lith_host_look(float yaw_delta, float pitch_delta);
void lith_host_set_controls(uint32_t flags);
float lith_host_player_x(void);
float lith_host_player_y(void);
float lith_host_player_z(void);
float lith_host_player_yaw(void);
float lith_host_player_pitch(void);
int lith_host_objectives_total(void);
float lith_host_weapon_damage(void);
const char *lith_host_weapon_name(void);
const char *lith_host_gadget_name(void);
const char *lith_host_mission_level(void);
int lith_host_save(const char *path);
int lith_host_load(const char *path);
void lith_host_render(uint32_t *pixels, int width, int height);
int lith_host_frame_width(void);
int lith_host_frame_height(void);
uint32_t lith_host_last_crc(void);
const char *lith_host_menu_art(void);

#ifdef __cplusplus
}
#endif
