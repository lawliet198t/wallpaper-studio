use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::{AppHandle, Manager};

use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize, Default)]
struct VideoMetadata {
    thumb_path: String,
    preview_path: Option<String>,
    color: String,
}

fn app_data_dir(app_handle: &AppHandle) -> Result<PathBuf, String> {
    app_handle
        .path()
        .app_local_data_dir()
        .map_err(|e| e.to_string())
}

fn hash_video_path(video_path: &str) -> u64 {
    use std::collections::hash_map::DefaultHasher;
    use std::hash::{Hash, Hasher};

    let mut hasher = DefaultHasher::new();
    video_path.hash(&mut hasher);
    hasher.finish()
}

fn probe_duration_seconds(video_path: &str) -> Option<f64> {
    let output = Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            video_path,
        ])
        .output()
        .ok()?;

    if !output.status.success() {
        return None;
    }

    let raw = String::from_utf8_lossy(&output.stdout);
    raw.trim().parse::<f64>().ok().filter(|duration| *duration > 0.0)
}

fn seek_position_for_video(video_path: &str) -> String {
    let duration = probe_duration_seconds(video_path).unwrap_or(0.0);
    let seek_seconds = if duration > 1.0 {
        (duration * 0.10).clamp(1.0, (duration - 0.5).max(1.0))
    } else {
        1.0
    };
    format!("{seek_seconds:.2}")
}

fn extract_dominant_color_from_image(image_path: &PathBuf) -> Result<String, String> {
    let output = Command::new("ffmpeg")
        .args([
            "-v",
            "error",
            "-i",
            image_path.to_str().ok_or("Invalid thumbnail path")?,
            "-vf",
            "scale=1:1:flags=area",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ])
        .stdout(Stdio::piped())
        .output()
        .map_err(|e| format!("Failed to run ffmpeg for color: {}", e))?;

    if output.status.success() && output.stdout.len() >= 3 {
        Ok(format!(
            "#{:02x}{:02x}{:02x}",
            output.stdout[0], output.stdout[1], output.stdout[2]
        ))
    } else {
        Err("ffmpeg failed to extract dominant color".into())
    }
}

#[tauri::command]
fn process_video(video_path: String) -> Result<String, String> {
    let data_dir = dirs::data_local_dir()
        .ok_or("No data dir")?
        .join("wallpaper-studio");
    let thumbnail_dir = data_dir.join("thumbnails");
    let preview_dir = data_dir.join("previews");
    std::fs::create_dir_all(&thumbnail_dir).map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&preview_dir).map_err(|e| e.to_string())?;

    let hash = hash_video_path(&video_path);

    let thumb_path = thumbnail_dir.join(format!("{}.jpg", hash));
    let preview_path = preview_dir.join(format!("{}_preview.mp4", hash));
    let metadata_path = thumbnail_dir.join(format!("{}.json", hash));
    let seek_position = seek_position_for_video(&video_path);

    let mut thumb_created = thumb_path.exists();
    if !thumb_created {
        let status = Command::new("ffmpeg")
            .args([
                "-v",
                "error",
                "-y",
                "-ss",
                &seek_position,
                "-i",
                &video_path,
                "-frames:v",
                "1",
                "-vf",
                "scale=640:-2",
                "-q:v",
                "2",
                thumb_path.to_str().ok_or("Invalid thumbnail path")?,
            ])
            .status()
            .map_err(|e| format!("Failed to run ffmpeg for thumbnail: {}", e))?;
        thumb_created = status.success();
    }

    let mut preview_result = None;
    if !preview_path.exists() {
        let status = Command::new("ffmpeg")
            .args([
                "-v",
                "error",
                "-y",
                "-ss",
                &seek_position,
                "-i",
                &video_path,
                "-t",
                "6",
                "-an",
                "-vf",
                "scale=640:-2,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "28",
                "-movflags",
                "+faststart",
                preview_path.to_str().ok_or("Invalid preview path")?,
            ])
            .status()
            .map_err(|e| format!("Failed to run ffmpeg for preview: {}", e))?;
        if status.success() {
            preview_result = Some(preview_path.to_string_lossy().into_owned());
        }
    } else {
        preview_result = Some(preview_path.to_string_lossy().into_owned());
    }

    let mut hex_color = String::from("#534ab7"); // fallback
    if thumb_created {
        if let Ok(color) = extract_dominant_color_from_image(&thumb_path) {
            hex_color = color;
        }
    }

    let meta = VideoMetadata {
        thumb_path: thumb_path.to_string_lossy().into_owned(),
        preview_path: preview_result,
        color: hex_color,
    };

    let _ = std::fs::write(
        metadata_path,
        serde_json::to_string(&meta).map_err(|e| e.to_string())?,
    );

    Ok(serde_json::to_string(&meta).unwrap())
}

#[tauri::command]
fn download_video_url(url: String) -> Result<String, String> {
    let output_dir = dirs::data_local_dir()
        .ok_or("No data dir")?
        .join("wallpaper-studio");
    std::fs::create_dir_all(&output_dir).map_err(|e| e.to_string())?;

    let is_youtube = url.contains("youtube.com") || url.contains("youtu.be");
    
    if is_youtube {
        let output_dir_str = output_dir.to_string_lossy().into_owned();
        // Fallback to youtube_scraper.py in the project root
        let script_path = "/home/sashna/wallpaper_player/youtube_scraper.py";
        
        let status = Command::new("python3")
            .args([
                script_path,
                &url,
                "--output-dir",
                &output_dir_str,
                "--direct",
                "--headless"
            ])
            .status()
            .map_err(|e| format!("Failed to download with scraper: {}", e))?;

        if !status.success() {
            return Err("yt-dlp failed to download video".into());
        }
        
        // Find the most recently downloaded file in the output directory
        let mut latest_file = None;
        let mut latest_time = std::time::UNIX_EPOCH;
        if let Ok(entries) = std::fs::read_dir(&output_dir) {
            for entry in entries.flatten() {
                if let Ok(metadata) = entry.metadata() {
                    if let Ok(modified) = metadata.modified() {
                        if modified > latest_time {
                            latest_time = modified;
                            latest_file = Some(entry.path());
                        }
                    }
                }
            }
        }
        
        latest_file.map(|p| p.to_string_lossy().into_owned()).ok_or("Could not find downloaded file".into())
    } else {
        let filename = url.split('/').last().unwrap_or("downloaded_video.mp4");
        let output_path = output_dir.join(filename).to_string_lossy().into_owned();
        let status = Command::new("wget")
            .args(["-O", &output_path, &url])
            .status()
            .map_err(|e| format!("Failed to run wget: {}", e))?;

        if !status.success() {
            return Err("wget failed to download video".into());
        }
        
        Ok(output_path)
    }
}

#[tauri::command]
fn load_library(app_handle: AppHandle) -> Result<String, String> {
    let data_dir = app_data_dir(&app_handle)?;
    let file_path = data_dir.join("library.json");
    if file_path.exists() {
        std::fs::read_to_string(file_path).map_err(|e| e.to_string())
    } else {
        Ok("[]".to_string())
    }
}

#[tauri::command]
fn save_library(app_handle: AppHandle, library_json: String) -> Result<(), String> {
    let data_dir = app_data_dir(&app_handle)?;
    std::fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;
    let file_path = data_dir.join("library.json");
    std::fs::write(file_path, library_json).map_err(|e| e.to_string())
}

#[tauri::command]
fn play_wallpaper(video_path: String, tps: u32, scale: u32, pause_fs: bool, loop_play: bool) -> Result<(), String> {
    println!("Playing: {}", video_path);
    let mut cmd = Command::new("bash");
    cmd.arg("-c").arg(format!("/home/sashna/wallpaper_player/change-wallpaper \"{}\"", video_path));
    
    // Pass settings as environment variables
    let scale_env = if scale < 100 { format!("1280:-2") } else { String::new() };
    if !scale_env.is_empty() {
        cmd.env("WALLPAPER_SCALE", scale_env);
    }
    cmd.env("WALLPAPER_FPS", tps.to_string());
    cmd.env("WALLPAPER_PAUSE_FULLSCREEN", if pause_fs { "1" } else { "0" });
    cmd.env("WALLPAPER_LOOP", if loop_play { "1" } else { "0" });
    
    cmd.spawn().map_err(|e| format!("Failed to spawn player: {}", e))?;
    Ok(())
}

#[tauri::command]
fn stop_wallpaper() -> Result<(), String> {
    let mut cmd = Command::new("bash");
    cmd.arg("-c").arg("/home/sashna/wallpaper_player/change-wallpaper --stop");
    let status = cmd.status().map_err(|e| format!("Failed to run script: {}", e))?;

    if status.success() { Ok(()) } else { Err("Script failed".to_string()) }
}

#[tauri::command]
fn read_file_bytes(path: String) -> Result<tauri::ipc::Response, String> {
    let bytes = std::fs::read(path).map_err(|e| e.to_string())?;
    Ok(tauri::ipc::Response::new(bytes))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            process_video,
            download_video_url,
            load_library,
            save_library,
            play_wallpaper,
            stop_wallpaper,
            read_file_bytes
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
