// Included by ruffle_core's movie loader. The original HUD loads the level's
// DDS through loadMovie("img://" + ...), both in the radar and on the PDA.
use super::Error;
use image::{ImageDecoder, codecs::dds::DdsDecoder};
use ruffle_render::bitmap::{Bitmap, BitmapFormat};

fn decoder(data: &[u8]) -> Result<DdsDecoder<&[u8]>, Error> {
    if data.len() < 128 || &data[84..88] != b"DXT1" {
        return Err(Error::FetchError("Expected a DXT1 level image".into()));
    }
    let dds = DdsDecoder::new(data).map_err(|e| Error::FetchError(e.to_string()))?;
    let (width, height) = dds.dimensions();
    if !(4..=2048).contains(&width)
        || !(4..=2048).contains(&height)
        || dds.total_bytes() != 3 * u64::from(width) * u64::from(height)
        || data.len() < 128 + (width * height / 2) as usize
    {
        return Err(Error::FetchError(
            "Unsupported level image dimensions".into(),
        ));
    }
    Ok(dds)
}

pub fn dimensions(data: &[u8]) -> Result<(u32, u32), Error> {
    Ok(decoder(data)?.dimensions())
}

pub fn decode(data: &[u8]) -> Result<Bitmap<'static>, Error> {
    let dds = decoder(data)?;
    let (width, height) = dds.dimensions();
    let mut pixels = vec![0; dds.total_bytes() as usize];
    dds.read_image(&mut pixels)
        .map_err(|e| Error::FetchError(e.to_string()))?;
    Ok(Bitmap::new(width, height, BitmapFormat::Rgb, pixels))
}
