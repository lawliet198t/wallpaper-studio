# Wallpaper Studio

A high-performance, dynamic video wallpaper engine and library manager designed specifically for **Linux (X11)**.

Wallpaper Studio is built with a fast Rust/Tauri backend and a responsive React frontend. It allows you to seamlessly manage a library of video wallpapers, import from local files, or download directly from YouTube using a hyper-fast, GPU-accelerated parallel scraping engine.

## Features

- **Interactive UI**: A beautiful, responsive frosted-glass interface to browse your wallpaper collection.
- **Lazy-Loaded Previews**: Instantly hover over a library item to play a preview snippet. Previews are aggressively memory-managed using `IntersectionObserver` to ensure zero UI freezes, even with hundreds of videos.
- **Lightning-Fast YouTube Importer**: Includes an additive `youtube_scraper.py` that utilizes chunked, parallel FFmpeg streams to download YouTube streams up to 10x faster than traditional sequentially.
- **GPU Auto-Detection**: The scraper automatically detects an NVIDIA GPU via `nvidia-smi` and switches to hardware-accelerated NVENC encoding for downloading.
- **Zero-Bloat IPC**: Communicates directly via binary memory streams (`Uint8Array`) between Rust and Javascript, bypassing sluggish JSON serialization for video files.

## OS Compatibility

**Currently built for Linux (X11 only)**

The wallpaper playback relies heavily on Linux desktop infrastructure. Under the hood, it uses the included `change-wallpaper` bash script which orchestrates:
- `xwinwrap` (Creates the wallpaper window below the desktop icons)
- `mpv` (Renders the actual MP4 file inside the `xwinwrap` overlay)

*Note: Wayland is currently not supported for video wallpaper playback due to the lack of an `xwinwrap` equivalent that hooks into the desktop layer.*

## Setup & Dependencies

Make sure the following dependencies are installed on your Linux system:
- `ffmpeg` (Required for generating thumbnails, video previews, and the YouTube scraper)
- `yt-dlp` (For metadata extraction from YouTube)
- `mpv` (For rendering video as a wallpaper)
- `xwinwrap` (For binding the video player to the desktop background layer)

## Usage

1. Launch the Tauri desktop app:
   ```bash
   cd wallpaper-studio
   npm install
   npm run tauri dev
   ```

2. **Add Local Videos**: Drag and drop videos into the UI, or use the "Import Local" button.
3. **Download from YouTube**: Click "Add from URL" and paste a YouTube link. The backend will automatically invoke the parallel GPU-accelerated `youtube_scraper.py` script.
4. **Play**: Click the "Set as Wallpaper" button to instantly bind the video to your X11 desktop background.
