// Each CryEngine Flash instance has its own stage, local clock and clip tree.
// A single transparent WebGL surface collects their drawing in CE render order.
use ruffle_core::{Color, swf::Twips};
use ruffle_render::{
    backend::{
        BitmapCacheEntry, Context3D, Context3DProfile, PixelBenderOutput, PixelBenderTarget,
        RenderBackend, ShapeHandle, ViewportDimensions,
    },
    bitmap::{Bitmap, BitmapHandle, BitmapSource, PixelRegion, RgbaBufRead, SyncHandle},
    commands::{Command, CommandList},
    error::Error,
    matrix::Matrix,
    pixel_bender::{PixelBenderShader, PixelBenderShaderHandle},
    pixel_bender_support::PixelBenderShaderArgument,
    quality::StageQuality,
    shape_utils::DistilledShape,
};
use ruffle_render_webgl::WebGlRenderBackend;
use std::{
    borrow::Cow,
    cell::{Cell, RefCell},
    num::NonZeroU32,
    rc::Rc,
};
use web_sys::OffscreenCanvas;

pub fn dimensions(width: u32, height: u32) -> ViewportDimensions {
    ViewportDimensions {
        width,
        height,
        scale_factor: 1.0,
    }
}

pub struct Composite {
    renderer: RefCell<WebGlRenderBackend>,
    commands: RefCell<CommandList>,
    populated: Cell<bool>,
}

impl Composite {
    pub fn new(canvas: &OffscreenCanvas) -> Result<Rc<Self>, String> {
        let mut renderer =
            WebGlRenderBackend::new(canvas, true, StageQuality::High).map_err(|e| e.to_string())?;
        renderer.set_viewport_dimensions(dimensions(canvas.width(), canvas.height()));
        Ok(Rc::new(Self {
            renderer: RefCell::new(renderer),
            commands: RefCell::new(CommandList::new()),
            populated: Cell::new(false),
        }))
    }

    pub fn present(&self) {
        let commands = self.commands.take();
        // Clear once when the last movie is hidden, including on cutscene entry.
        if !self.populated.replace(!commands.is_empty()) && commands.is_empty() {
            return;
        }
        self.renderer.borrow_mut().submit_frame(
            Color {
                r: 0,
                g: 0,
                b: 0,
                a: 0,
            },
            commands,
            Vec::new(),
        );
    }
}

fn translate(commands: &mut CommandList, offset: Matrix) {
    for command in &mut commands.commands {
        match command {
            Command::RenderBitmap { transform, .. }
            | Command::RenderShape { transform, .. }
            | Command::RenderStage3D { transform, .. } => {
                transform.matrix = offset * transform.matrix
            }
            Command::DrawRect { matrix, .. }
            | Command::DrawLine { matrix, .. }
            | Command::DrawLineRect { matrix, .. } => *matrix = offset * *matrix,
            Command::RenderAlphaMask {
                maskee_commands,
                mask_commands,
            } => {
                translate(maskee_commands, offset);
                translate(mask_commands, offset);
            }
            Command::Blend(list, _) => translate(list, offset),
            _ => {}
        }
    }
}

pub struct MovieViewport {
    pub display: Rc<Composite>,
    pub origin: Rc<Cell<(i32, i32)>>,
    pub size: ViewportDimensions,
}

impl RenderBackend for MovieViewport {
    fn viewport_dimensions(&self) -> ViewportDimensions {
        self.size
    }
    fn set_viewport_dimensions(&mut self, size: ViewportDimensions) {
        self.size = size;
    }

    fn submit_frame(&mut self, _: Color, mut commands: CommandList, _: Vec<BitmapCacheEntry>) {
        let (x, y) = self.origin.get();
        if x != 0 || y != 0 {
            translate(
                &mut commands,
                Matrix::translate(Twips::from_pixels_i32(x), Twips::from_pixels_i32(y)),
            );
        }
        self.display
            .commands
            .borrow_mut()
            .commands
            .append(&mut commands.commands);
    }

    fn register_shape(&mut self, shape: DistilledShape, source: &dyn BitmapSource) -> ShapeHandle {
        self.display
            .renderer
            .borrow_mut()
            .register_shape(shape, source)
    }
    fn register_shape_with_scale(
        &mut self,
        shape: DistilledShape,
        source: &dyn BitmapSource,
        scale: f32,
    ) -> ShapeHandle {
        self.display
            .renderer
            .borrow_mut()
            .register_shape_with_scale(shape, source, scale)
    }
    fn register_bitmap(&mut self, bitmap: Bitmap<'_>) -> Result<BitmapHandle, Error> {
        self.display.renderer.borrow_mut().register_bitmap(bitmap)
    }
    fn update_texture(
        &mut self,
        bitmap: &BitmapHandle,
        image: Bitmap<'_>,
        area: PixelRegion,
    ) -> Result<(), Error> {
        self.display
            .renderer
            .borrow_mut()
            .update_texture(bitmap, image, area)
    }
    fn create_empty_texture(
        &mut self,
        w: NonZeroU32,
        h: NonZeroU32,
    ) -> Result<BitmapHandle, Error> {
        self.display
            .renderer
            .borrow_mut()
            .create_empty_texture(w, h)
    }
    fn render_offscreen(
        &mut self,
        bitmap: BitmapHandle,
        c: CommandList,
        q: StageQuality,
        bounds: PixelRegion,
    ) -> Option<Box<dyn SyncHandle>> {
        self.display
            .renderer
            .borrow_mut()
            .render_offscreen(bitmap, c, q, bounds)
    }
    fn resolve_sync_handle(
        &mut self,
        sync: Box<dyn SyncHandle>,
        rgba: RgbaBufRead,
    ) -> Result<(), Error> {
        self.display
            .renderer
            .borrow_mut()
            .resolve_sync_handle(sync, rgba)
    }
    fn create_context3d(&mut self, p: Context3DProfile) -> Result<Box<dyn Context3D>, Error> {
        self.display.renderer.borrow_mut().create_context3d(p)
    }
    fn compile_pixelbender_shader(
        &mut self,
        s: PixelBenderShader,
    ) -> Result<PixelBenderShaderHandle, Error> {
        self.display
            .renderer
            .borrow_mut()
            .compile_pixelbender_shader(s)
    }
    fn run_pixelbender_shader(
        &mut self,
        s: PixelBenderShaderHandle,
        args: &[PixelBenderShaderArgument],
        target: &PixelBenderTarget,
    ) -> Result<PixelBenderOutput, Error> {
        self.display
            .renderer
            .borrow_mut()
            .run_pixelbender_shader(s, args, target)
    }
    fn name(&self) -> &'static str {
        "CryEngine HUD"
    }
    fn debug_info(&self) -> Cow<'static, str> {
        self.display.renderer.borrow().debug_info()
    }
    fn set_quality(&mut self, _: StageQuality) {} // Shared surface quality is fixed on creation.
}
