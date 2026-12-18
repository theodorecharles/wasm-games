mod fonts;
mod render;

use js_sys::Array;
use render::{Composite, MovieViewport, dimensions};
use ruffle_core::{
    FloatDuration, LoadBehavior, Player, PlayerBuilder, StageScaleMode,
    backend::navigator::CeMovieLibrary,
    config::Letterbox,
    external::{FsCommandProvider, Value},
    tag_utils::SwfMovieData,
};
use std::{
    cell::{Cell, RefCell},
    collections::VecDeque,
    rc::Rc,
    sync::{Arc, Mutex},
    time::Duration,
};
use wasm_bindgen::prelude::*;
use web_sys::OffscreenCanvas;

#[wasm_bindgen]
pub struct Display {
    display: Rc<Composite>,
    font: Vec<u8>,
    library: CeMovieLibrary,
}

#[derive(Clone, Default)]
struct Commands(Rc<RefCell<VecDeque<(String, String)>>>);

impl FsCommandProvider for Commands {
    fn on_fs_command(&self, command: &str, args: &str) -> bool {
        let mut pending = self.0.borrow_mut();
        // The host has no general script callback. The engine adapter dispatches
        // just the known commands of each supported HUD instance.
        if command.len() > 64 || args.len() > 255 || pending.len() >= 32 {
            return false;
        }
        pending.push_back((command.to_owned(), args.to_owned()));
        true
    }
}

#[wasm_bindgen]
pub struct Movie {
    player: Arc<Mutex<Player>>,
    commands: Commands,
    origin: Rc<Cell<(i32, i32)>>,
    width: u32,
    height: u32,
}

#[wasm_bindgen]
impl Display {
    #[wasm_bindgen(constructor)]
    pub fn new(canvas: OffscreenCanvas) -> Result<Display, JsValue> {
        console_error_panic_hook::set_once();
        Ok(Display {
            display: Composite::new(&canvas)?,
            font: Vec::new(),
            library: CeMovieLibrary::default(),
        })
    }

    pub fn localize(&self, callback: js_sys::Function) {
        ruffle_core::ce_text::register(Box::new(move |key| {
            callback
                .call1(&JsValue::UNDEFINED, &key.into())
                .ok()?
                .as_string()
        }))
    }

    pub fn thumbnails(&mut self, callback: js_sys::Function) {
        self.library.thumbnails(Rc::new(move |name| {
            let result = callback.call1(&JsValue::UNDEFINED, &name.into()).ok()?;
            let bytes = result.dyn_into::<js_sys::Uint8Array>().ok()?;
            (bytes.length() <= 4 + 512 * 288 * 3).then(|| bytes.to_vec())
        }));
    }

    pub fn child(&self, name: &str, bytes: &[u8]) -> Result<(), JsValue> {
        self.library
            .insert(name, fonts::resolve(bytes, &self.font)?);
        Ok(())
    }

    pub fn level_map(&self, key: &str, bytes: &[u8]) -> Result<(), JsValue> {
        if bytes.len() > 2_097_280
            || !bytes.starts_with(b"DDS ")
            || !key.starts_with("levels/")
            || !key.ends_with(".dds")
        {
            return Err("Unsupported level map".into());
        }
        self.library.set_map(key, bytes);
        Ok(())
    }
    pub fn body_font(&mut self, bytes: &[u8]) -> Result<(), JsValue> {
        self.font = fonts::body_font(bytes)?;
        Ok(())
    }

    pub fn load(&self, name: &str, bytes: &[u8]) -> Result<Movie, JsValue> {
        let resolved = fonts::resolve(bytes, &self.font)?;
        let data =
            SwfMovieData::from_data(&resolved, format!("file:///Libs/UI/{name}.swf"), None, None)
                .map_err(|e| e.to_string())?;
        let width = data.width().to_pixels().round() as u32;
        let height = data.height().to_pixels().round() as u32;
        if !(1..=8192).contains(&width)
            || !(1..=8192).contains(&height)
            || data.frame_rate().to_f64() <= 0.0
        {
            return Err("Bad HUD movie header".into());
        }
        let origin = Rc::new(Cell::new((0, 0)));
        let commands = Commands::default();
        let viewport = MovieViewport {
            display: self.display.clone(),
            origin: origin.clone(),
            size: dimensions(width, height),
        };
        let player = PlayerBuilder::new()
            .with_movie(data)
            .with_autoplay(true)
            .with_renderer(viewport)
            .with_navigator(self.library.clone())
            .with_viewport_dimensions(width, height, 1.0)
            .with_letterbox(Letterbox::Off)
            .with_scale_mode(StageScaleMode::ExactFit, true)
            .with_max_execution_duration(Duration::from_millis(150))
            .with_load_behavior(LoadBehavior::Blocking)
            .with_fs_commands(Box::new(commands.clone()))
            .with_default_font(true)
            .build();
        {
            let mut player = player.lock().unwrap();
            player.set_window_mode("transparent");
            player.run_frame();
        }
        Ok(Movie {
            player,
            origin,
            commands,
            width,
            height,
        })
    }

    pub fn present(&self) {
        self.display.present();
    }
}

fn from_js(value: JsValue) -> Value {
    if let Some(b) = value.as_bool() {
        Value::Bool(b)
    } else if let Some(f) = value.as_f64() {
        Value::Number(f)
    } else if let Some(s) = value.as_string() {
        Value::String(s)
    } else if value.is_null() {
        Value::Null
    } else {
        Value::Undefined
    }
}

#[wasm_bindgen]
impl Movie {
    #[wasm_bindgen(getter)]
    pub fn width(&self) -> u32 {
        self.width
    }
    #[wasm_bindgen(getter)]
    pub fn height(&self) -> u32 {
        self.height
    }

    pub fn viewport(&self, x: i32, y: i32, w: u32, h: u32) {
        self.origin.set((x, y));
        let mut p = self.player.lock().unwrap();
        let old = p.renderer().viewport_dimensions();
        if old.width != w || old.height != h {
            p.set_viewport_dimensions(dimensions(w, h));
        }
    }
    pub fn advance(&self, seconds: f64) {
        if seconds.is_finite() && seconds > 0.0 {
            self.player
                .lock()
                .unwrap()
                .tick(FloatDuration::from_secs(seconds.min(0.5)));
        }
    }
    pub fn render(&self) {
        self.player.lock().unwrap().render();
    }
    pub fn command(&self) -> Option<Array> {
        self.commands
            .0
            .borrow_mut()
            .pop_front()
            .map(|(name, arg)| Array::of2(&name.into(), &arg.into()))
    }
    pub fn cursor(&self, kind: u8, x: f64, y: f64) {
        use ruffle_core::{PlayerEvent, events::MouseButton};
        let event = match kind {
            1 => PlayerEvent::MouseDown {
                x,
                y,
                button: MouseButton::Left,
                index: None,
            },
            2 => PlayerEvent::MouseUp {
                x,
                y,
                button: MouseButton::Left,
            },
            _ => PlayerEvent::MouseMove { x, y },
        };
        self.player.lock().unwrap().handle_event(event);
    }
    pub fn input(&self, key: &str, shift: bool) {
        use ruffle_core::{PlayerEvent, events::TextControlCode as Code};
        let edit = match key {
            "Backspace" => Code::Backspace,
            "Delete" => Code::Delete,
            "Enter" => Code::Enter,
            "ArrowLeft" => {
                if shift {
                    Code::SelectLeft
                } else {
                    Code::MoveLeft
                }
            }
            "ArrowRight" => {
                if shift {
                    Code::SelectRight
                } else {
                    Code::MoveRight
                }
            }
            "Home" => {
                if shift {
                    Code::SelectLeftLine
                } else {
                    Code::MoveLeftLine
                }
            }
            "End" => {
                if shift {
                    Code::SelectRightLine
                } else {
                    Code::MoveRightLine
                }
            }
            "SelectAll" => Code::SelectAll,
            _ => {
                let mut chars = key.chars();
                if let Some(codepoint) = chars.next()
                    && chars.next().is_none()
                    && !codepoint.is_control()
                {
                    self.player
                        .lock()
                        .unwrap()
                        .handle_event(PlayerEvent::TextInput { codepoint });
                }
                return;
            }
        };
        self.player
            .lock()
            .unwrap()
            .handle_event(PlayerEvent::TextControl { code: edit });
    }
    pub fn wheel(&self, lines: f64) {
        use ruffle_core::{PlayerEvent, events::MouseWheelDelta};
        self.player
            .lock()
            .unwrap()
            .handle_event(PlayerEvent::MouseWheel {
                delta: MouseWheelDelta::Lines(lines.clamp(-8.0, 8.0)),
            });
    }
    pub fn action(&self, kind: u8, path: &str, args: Array) -> JsValue {
        let args = args.iter().map(from_js).collect();
        let result = self.player.lock().unwrap().ce_avm1(kind, path, args);
        match result {
            Some(Value::Bool(v)) => JsValue::from_bool(v),
            Some(Value::Number(v)) => JsValue::from_f64(v),
            Some(Value::String(v)) => JsValue::from_str(&v),
            Some(Value::Undefined) if kind == 0 => JsValue::NULL, // Successful void method
            _ => JsValue::UNDEFINED,
        }
    }
}
