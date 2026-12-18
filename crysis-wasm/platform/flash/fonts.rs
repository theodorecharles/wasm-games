// The HUD SWFs use ImportAssets2 to get Font_Body. Resolve it in memory
// from the installed localization pack. Never request movies over HTTP.
use ruffle_core::swf::{self, Compression, TagCode};

fn tag<'a>(bytes: &mut &'a [u8], version: u8) -> Result<(u16, &'a [u8]), String> {
    let mut reader = swf::read::Reader::new(bytes, version);
    let (kind, size) = reader
        .read_tag_code_and_length()
        .map_err(|e| e.to_string())?;
    let (value, rest) = reader
        .get_ref()
        .split_at_checked(size)
        .ok_or("Short UI record")?;
    *bytes = rest;
    Ok((kind, value))
}

fn decode(data: &[u8]) -> Result<swf::SwfBuf, String> {
    let len = data.get(4..8).ok_or("Missing UI header")?;
    let n = u32::from_le_bytes(len.try_into().unwrap());
    if n > 8 * 1024 * 1024 || n < 12 {
        return Err("Invalid UI movie size".into());
    }
    swf::read::decompress_swf(data).map_err(|e| e.to_string())
}

pub fn body_font(bytes: &[u8]) -> Result<Vec<u8>, String> {
    let swf = decode(bytes)?;
    let mut bytes = &swf.data[..];
    let mut font = None;
    let mut exported = false;
    while !bytes.is_empty() {
        let (kind, value) = tag(&mut bytes, swf.header.version())?;
        if kind == TagCode::DefineFont3 as u16 && value.starts_with(&[1, 0]) {
            font = Some(value[2..].to_vec());
        }
        if kind == TagCode::ExportAssets as u16 && value == b"\x01\0\x01\0Font_Body\0" {
            exported = true;
        }
    }
    font.filter(|_| exported)
        .ok_or_else(|| "Missing localized Font_Body".into())
}

pub fn resolve(bytes: &[u8], font: &[u8]) -> Result<Vec<u8>, String> {
    let swf = decode(bytes)?;
    if swf.header.is_action_script_3() {
        return Err("Expected an AVM1 HUD".into());
    }
    let mut header = swf.header.swf_header().clone();
    header.compression = Compression::None;
    let mut bytes = &swf.data[..];
    let mut tags = Vec::with_capacity(bytes.len());
    while !bytes.is_empty() {
        let before = bytes;
        let (kind, value) = tag(&mut bytes, header.version)?;
        if kind == TagCode::ImportAssets2 as u16 {
            let entry = value
                .strip_prefix(b"HUD_Font_LocFont.swf\0\x01\0\x01\0")
                .ok_or("Unsupported HUD import")?;
            if entry.get(2..) != Some(b"Font_Body\0") || font.is_empty() {
                return Err("Missing HUD font".into());
            }
            let code = ((TagCode::DefineFont3 as u16) << 6) | 63;
            tags.extend_from_slice(&code.to_le_bytes());
            tags.extend_from_slice(&((font.len() + 2) as u32).to_le_bytes());
            tags.extend_from_slice(&entry[..2]);
            tags.extend_from_slice(font);
        } else {
            tags.extend_from_slice(&before[..before.len() - bytes.len()]);
        }
    }
    let mut out = Vec::new();
    swf::write::write_swf_raw_tags(&header, &tags, &mut out).map_err(|e| e.to_string())?;
    Ok(out)
}
