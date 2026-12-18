"""Register only verified Open1560 source translations, in build order."""

import importlib
import re


ENABLED = ("simulation", "rotate", "statics", "colors", "textures", "manager",
           "views", "menus", "physics", "input", "draw", "software", "camera", "projection", "cells",
           "world", "render_web", "constants", "diagnostics", "metadata", "sorting",
           "bounds", "mesh", "single", "portals", "suspension", "hud", "profile", "driver",
           "positions", "instances", "meshlight", "race_loop", "hud_init", "registrations",
           "vehicle_camera", "effects", "city_objects", "vehicle", "mesh_cache", "interface",
           "startup", "bound_loader", "joints", "trailer", "wheel", "road_info",
           "lamp", "modes", "contacts", "bound_edges", "impact", "solver", "body_matrix",
           "joint_torque", "field_types", "audio_fields", "dashboard", "widgets", "text_render",
           "joint_update", "traffic", "pedestrian", "force_feedback", "dof", "skeleton", "crt",
           "animation_mesh", "pedestrian_motion", "car_audio", "siren", "audio_manager",
           "city_animation", "race_modes", "weather_audio", "sound_stream", "cops_race",
           "commentary", "surface_audio", "sound", "multiplayer", "ambient_audio", "ai_route",
           "launcher", "player_surface", "selection", "vehicle_manager", "peer_motion", "controls",
           "ai_sound", "placement", "next_link", "goals", "audio_cache", "settings",
           "sound_buffer", "dialogs", "street_graph", "car_parts", "team_settings",
           "ambient_vehicle", "city_sounds", "showcase", "chase_collision", "text_roller",
           "ambient_goals", "audio_options", "arena_ui", "setup_controls", "host_menu",
           "chase_drive", "chase_route", "city_dialogs", "select_menu", "reverb", "car_reinit",
           "race_events", "peer_events", "audio_reinit", "audio_mix", "audio_device",
           "window_focus", "web_stream", "sound_loader", "connection_fields", "connection_dialogs",
           "join_menu", "lobby_ui", "menu_events", "outgoing", "roster_lookup", "disc_device",
           "session_display", "protocol_ui", "disc_hud", "disc_controls", "win_watchers",
           "browser_controls", "native_mixer", "session_create", "owner_events",
           "provider_caps", "session_menu", "player_registration", "provider_platform")


def units(assembly, source, output, write, ports, patches):
    cpp = []
    for name in ENABLED:
        module = importlib.import_module(f"{__name__}.{name}")
        for path, patch in getattr(module, "PORTS", {}).items():
            if path in ports or path in patches:
                raise ValueError(f"Conflicting {name} patch for {path}")
            ports[path] = patch
        for path in getattr(module, "SOURCES", ()):
            if not re.fullmatch(r"(?:[\w-]+/)*[\w-]+\.cpp", path) or not (source / path).is_file():
                raise ValueError(f"Invalid {name} source {path!r}")
            cpp.append(path)
        if hasattr(module, "generate"):
            body = module.generate(assembly)
            if not body.strip():
                raise ValueError(f"Expected translated source in {name}")
            path = f"units/{name}.cpp"
            write(output / path, body)
            cpp.append(path)
    # A previous invocation may have staged different modules. An explicit
    # list prevents stale files from ever becoming active via globbing.
    lines = [f'    "${{OPEN1560_CODE}}/{path}"' for path in dict.fromkeys(cpp)]
    write(output / "units.cmake", "set(MM1_UNIT_SOURCES\n" + "\n".join(lines) + "\n)\n")
