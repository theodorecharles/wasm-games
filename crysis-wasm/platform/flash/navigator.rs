// This module is included in ruffle_core::backend::navigator. Child movies
// come from CryPak, with selected save thumbnails read on demand.
type CeThumbnail = std::rc::Rc<dyn Fn(&str) -> Option<Vec<u8>>>;

#[derive(Clone, Default)]
pub struct CeMovieLibrary {
    thumbnail: Option<CeThumbnail>,
    // All live HUD timelines refer to the same map. A level or floor
    // change replaces it. Don't pin every campaign DDS in the worker.
    level_map: std::rc::Rc<std::cell::RefCell<Option<(String, Vec<u8>)>>>,
    files: std::rc::Rc<std::cell::RefCell<std::collections::HashMap<String, Vec<u8>>>>,
}
impl CeMovieLibrary {
    pub fn thumbnails(&mut self, callback: CeThumbnail) {
        self.thumbnail = Some(callback);
    }

    // The game delivers RGB after its BGR swap. A small in-memory PNG goes
    // through the same AVM1 loadMovie path as any embedded Flash image.
    fn read_thumbnail(&self, url: &str) -> Option<Vec<u8>> {
        use image::{ExtendedColorType, ImageEncoder, codecs::png::PngEncoder};
        let name = url.strip_prefix("img://")?.strip_suffix(".thumbnail")?;
        if name.is_empty()
            || name.len() > 220
            || name.contains("..")
            || name.contains(['/', '\\', '?', '#', ':', '%'])
        {
            return None;
        }
        let data = (self.thumbnail.as_ref()?)(name)?;
        let header = data.get(..4)?;
        let width = u32::from(u16::from_le_bytes([header[0], header[1]]));
        let height = u32::from(u16::from_le_bytes([header[2], header[3]]));
        if !(1..=512).contains(&width)
            || !(1..=288).contains(&height)
            || data.len() != 4 + (width * height * 3) as usize
        {
            return None;
        }
        let mut png = Vec::new();
        PngEncoder::new(&mut png)
            .write_image(&data[4..], width, height, ExtendedColorType::Rgb8)
            .ok()?;
        Some(png)
    }

    pub fn set_map(&self, key: &str, bytes: &[u8]) {
        self.level_map
            .replace(Some((format!("img://{key}"), bytes.to_vec())));
    }
    pub fn insert(&self, name: &str, bytes: Vec<u8>) {
        self.files
            .borrow_mut()
            .insert(name.to_ascii_lowercase(), bytes);
    }
}

struct CeMovieFile {
    url: String,
    bytes: Vec<u8>,
    length: u64,
}
impl SuccessResponse for CeMovieFile {
    fn url(&self) -> Cow<'_, str> {
        Cow::Borrowed(&self.url)
    }
    fn set_url(&mut self, url: String) {
        self.url = url;
    }
    fn body(self: Box<Self>) -> OwnedFuture<Vec<u8>, Error> {
        async_return(Ok(self.bytes))
    }
    fn text_encoding(&self) -> Option<&'static Encoding> {
        None
    }
    fn status(&self) -> u16 {
        200
    }
    fn redirected(&self) -> bool {
        false
    }
    fn next_chunk(&mut self) -> OwnedFuture<Option<Vec<u8>>, Error> {
        let data = std::mem::take(&mut self.bytes);
        async_return(Ok((!data.is_empty()).then_some(data)))
    }
    fn expected_length(&self) -> Result<Option<u64>, Error> {
        Ok(Some(self.length))
    }
}
impl NavigatorBackend for CeMovieLibrary {
    fn navigate_to_url(
        &self,
        _: &str,
        _: &str,
        _: Option<(NavigationMethod, IndexMap<String, String>)>,
    ) {
    }
    fn resolve_url(&self, path: &str) -> Result<Url, ParseError> {
        Url::parse("file:///Libs/UI/")?.join(path)
    }
    fn pre_process_url(&self, url: Url) -> Url {
        url
    }
    fn fetch(&self, request: Request) -> OwnedFuture<Box<dyn SuccessResponse>, ErrorResponse> {
        let url = request.url();
        if let Some((key, bytes)) = &*self.level_map.borrow()
            && key == url
        {
            return async_return(Ok(Box::new(CeMovieFile {
                url: key.clone(),
                bytes: bytes.clone(),
                length: bytes.len() as u64,
            })));
        }
        if let Some(bytes) = self.read_thumbnail(url) {
            return async_return(Ok(Box::new(CeMovieFile {
                url: url.to_owned(),
                length: bytes.len() as u64,
                bytes,
            })));
        }
        if let Ok(path) = self.resolve_url(url)
            && path.scheme() == "file"
            && path.host_str().is_none()
            && let Some(relative) = path.path().strip_prefix("/Libs/UI/")
        {
            let key = relative.to_ascii_lowercase();
            let key = key
                .strip_suffix(".swf")
                .or_else(|| key.strip_suffix(".gfx"))
                .unwrap_or("");
            if let Some(bytes) = self.files.borrow().get(key) {
                return async_return(Ok(Box::new(CeMovieFile {
                    url: path.to_string(),
                    bytes: bytes.clone(),
                    length: bytes.len() as u64,
                })));
            }
        }
        async_return(Err(create_fetch_error(
            url,
            "No matching installed UI asset",
        )))
    }
    fn spawn_future(&mut self, f: OwnedFuture<(), Error>) {
        NullSpawner.spawn_local(f);
    }
    fn connect_socket(
        &mut self,
        _: String,
        _: u16,
        _: Duration,
        handle: SocketHandle,
        _: Receiver<Vec<u8>>,
        sender: Sender<SocketAction>,
    ) {
        let _ = sender.try_send(SocketAction::Connect(handle, ConnectionState::Failed));
    }
}
