#!/usr/bin/env python3
"""
Hyper-Fast Parallel Stream Frame Extractor & Video Recombiner
Extracts frames directly from YouTube streams without downloading the video file.
Spawns multiple FFmpeg processes to process chunks of the stream in parallel.
Uses video_recombiner module for parallel encoding.
Supports GPU Acceleration (NVENC/CUDA) and Rich Visualization.
"""

import os
import sys
import json
import math
import time
import shutil
import argparse
import subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import logging
import re

# Rich Imports (Conditional)
try:
    from rich.live import Live
    from rich.table import Table
    from rich.progress import Progress, BarColumn, TextColumn, TimeRemainingColumn
    from rich.panel import Panel
    from rich.layout import Layout
    from rich.console import Console
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

# Import our new module
import video_recombiner

# Global Logger Placeholder
logger = None

class UnifiedLogger:
    def __init__(self, headless=False):
        self.headless = headless
        self.console = Console() if (RICH_AVAILABLE and not headless) else None
        
        if headless:
            logging.basicConfig(
                level=logging.INFO,
                format='%(asctime)s - %(message)s',
                datefmt='%H:%M:%S'
            )

    def print(self, text, style=None):
        if self.headless:
            # Strip Rich markup tags [bold], [/red] etc.
            clean_text = re.sub(r'\[/?[a-z\s=]+\]', '', text)
            logging.info(clean_text)
        elif self.console:
            self.console.print(text, style=style)
        else:
            print(text)

    def print_panel(self, text, title=None, border_style="green"):
        if self.headless:
            clean_text = re.sub(r'\[/?[a-z\s=]+\]', '', text)
            logging.info(f"--- {title} ---\n{clean_text}\n----------------")
        elif self.console:
            self.console.print(Panel(text, title=title, border_style=border_style))

def get_free_memory_mb():
    """Returns available memory in MB from /proc/meminfo"""
    try:
        with open('/proc/meminfo', 'r') as f:
            for line in f:
                if 'MemAvailable' in line:
                    kb = int(line.split()[1])
                    return kb // 1024
    except:
        return 0
    return 0

def has_nvidia_gpu():
    """Detects if an NVIDIA GPU is available"""
    try:
        subprocess.run(["nvidia-smi"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except:
        return False

def get_video_metadata(url):
    """
    Fetches video metadata and direct stream URL using yt-dlp.
    Forces H.264 (avc1) to ensure compatibility.
    """
    logger.print("[cyan][*] Fetching video metadata...[/cyan]")
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-J", # Dump JSON
        "-f", "bestvideo[ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        url
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        
        # Handle split formats
        if 'requested_formats' in data:
            data['url'] = data['requested_formats'][0]['url']
            data['audio_url'] = data['requested_formats'][1]['url']
        else:
            data['audio_url'] = None
            
        return data
    except subprocess.CalledProcessError as e:
        logger.print(f"[bold red][!] Error fetching metadata: {e.stderr}[/bold red]")
        sys.exit(1)

def extract_chunk(url, start_time, duration, start_frame, output_dir, chunk_id, fps, encode_video=False, use_gpu=False, progress_callback=None, direct_mode=False, audio_url=None):
    """
    Runs an FFmpeg process to extract frames for a specific time chunk.
    Optionally encodes those frames into a video segment immediately.
    If use_gpu is True, uses Dual Output to do both simultaneously on GPU.
    """
    # Pattern for output files: frame_0000123.jpg
    output_pattern = str(output_dir / "frame_%07d.jpg")
    chunk_video_path = output_dir.parent / f"chunk_{chunk_id:03d}.mp4"
    
    if direct_mode:
        # Direct Stream -> Video Chunk (No Frames)
        # We write directly to chunk_video_path.
        # Note: output_dir in direct mode is the base dir, so we use it directly or parent?
        # In main logic: if direct: frames_dir = base_dir.
        # So chunk_video_path should be:
        chunk_video_path = output_dir / f"chunk_{chunk_id:03d}.mp4"
        
        if progress_callback:
            progress_callback(chunk_id, "Transcoding", 0)
            
        cmd = ["nice", "-n", "10", "ffmpeg"]
        if use_gpu:
            cmd.extend(["-hwaccel", "cuda"])
            
        cmd.extend([
            "-ss", str(start_time),
            "-t", str(duration),
            "-i", url
        ])
        
        if audio_url:
             cmd.extend([
                "-ss", str(start_time),
                "-t", str(duration),
                "-i", audio_url,
                "-map", "0:v",
                "-map", "1:a",
                "-c:a", "copy"
             ])
        else:
             cmd.extend(["-map", "0:v", "-map", "0:a?"])
        
        # Encoding Settings
        if use_gpu:
             cmd.extend([
                "-c:v", "h264_nvenc",
                "-preset", "p4", "-cq", "19",
                "-pix_fmt", "yuv420p" # Ensure compatibility
             ])
        else:
             cmd.extend([
                "-c:v", "libx264",
                "-preset", "superfast", "-crf", "23",
                "-pix_fmt", "yuv420p"
             ])
             
        cmd.extend([
            "-y", "-hide_banner", "-loglevel", "error",
            str(chunk_video_path)
        ])
        
        try:
            subprocess.run(cmd, check=True)
            if progress_callback:
                progress_callback(chunk_id, "[green]Done[/green]", 100)
            return True
        except subprocess.CalledProcessError:
            if progress_callback:
                progress_callback(chunk_id, "[red]Failed[/red]", 0)
            return False

    # Original Frame Extraction Mode logic...
    chunk_video_path = output_dir.parent / f"chunk_{chunk_id:03d}.mp4"
    
    # Update Status
    if progress_callback:
        progress_callback(chunk_id, "Processing", 0)

    # Optimized GPU Dual Output Path
    if use_gpu and encode_video:
        # Use nice to lower priority and prevent system freeze
        cmd = ["nice", "-n", "10", "ffmpeg"]
        cmd.extend(["-hwaccel", "cuda"])
        
        cmd.extend([
            "-ss", str(start_time),
            "-t", str(duration),
            "-i", url
        ])
        
        if audio_url:
            cmd.extend([
                "-ss", str(start_time),
                "-t", str(duration),
                "-i", audio_url
            ])
        
        # Output 1: Video (NVENC)
        # We remove -pix_fmt yuv420p to allow auto-negotiation with CUDA frames
        cmd.extend([
            "-map", "0:v"
        ])
        
        if audio_url:
            cmd.extend(["-map", "1:a", "-c:a", "copy"])
        else:
            cmd.extend(["-map", "0:a?"])
            
        cmd.extend([
            "-c:v", "h264_nvenc",
            "-preset", "p4", # Medium
            "-cq", "19",     # High Quality
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            str(chunk_video_path)
        ])
        
        # Output 2: Frames (JPEG)
        cmd.extend([
            "-map", "0:v",
            "-start_number", str(start_frame),
            "-q:v", "2",
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            output_pattern
        ])
        
        try:
            subprocess.run(cmd, check=True)
            if progress_callback:
                progress_callback(chunk_id, "[green]Done[/green]", 100)
            return True
        except subprocess.CalledProcessError:
            # Fallback to standard path if optimization fails
            if progress_callback:
                progress_callback(chunk_id, "[yellow]Fallback[/yellow]", 0)
            # Proceed to standard execution below...
            pass

    # Standard CPU Path (or GPU Extract Only)
    # 1. Extract Frames
    cmd_extract = ["nice", "-n", "10", "ffmpeg"]
    
    if use_gpu:
        cmd_extract.extend(["-hwaccel", "cuda"])
        
    cmd_extract.extend([
        "-ss", str(start_time),
        "-t", str(duration),
        "-i", url,
        "-start_number", str(start_frame),
        "-q:v", "2", # High quality JPEG
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        output_pattern
    ])

    try:
        subprocess.run(cmd_extract, check=True)
        if progress_callback:
            progress_callback(chunk_id, "Extracted", 50)
    except subprocess.CalledProcessError:
        if progress_callback:
            progress_callback(chunk_id, "[red]Failed (Ext)[/red]", 0)
        return False

    # 2. Encode Video Segment (if requested, and not done via Dual Output)
    if encode_video:
        if progress_callback:
            progress_callback(chunk_id, "Encoding", 50)
            
        success = video_recombiner.encode_chunk(
            start_frame=start_frame,
            duration=duration,
            fps=fps,
            output_file=chunk_video_path,
            input_pattern=output_pattern,
            start_number=start_frame,
            use_gpu=use_gpu,
            audio_url=audio_url,
            audio_start_time=start_time
        )
        
        if not success:
            if progress_callback:
                progress_callback(chunk_id, "[red]Failed (Enc)[/red]", 50)
            return False
            
    if progress_callback:
        progress_callback(chunk_id, "[green]Done[/green]", 100)
    return True

class Dashboard:
    def __init__(self, num_workers):
        self.num_workers = num_workers
        self.worker_status = {i: ("Waiting", 0) for i in range(num_workers)}
        self.layout = Layout()
        self.layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body")
        )
        
    def update_worker(self, worker_id, status, percent):
        self.worker_status[worker_id] = (status, percent)
        
    def generate_table(self):
        table = Table(box=box.ROUNDED, title="Worker Status")
        table.add_column("ID", style="cyan", justify="center")
        table.add_column("Status", justify="center")
        table.add_column("Progress", justify="center")
        
        # Create a grid of workers
        rows = []
        for i in range(self.num_workers):
            status, percent = self.worker_status[i]
            
            # Colorize status
            status_style = "white"
            if status == "Extracting": status_style = "yellow"
            elif status == "Encoding": status_style = "blue"
            elif "Done" in status: status_style = "green"
            elif "Failed" in status: status_style = "red"
            
            bar = "█" * (int(percent / 10)) + "░" * (10 - int(percent / 10))
            
            table.add_row(str(i), f"[{status_style}]{status}[/{status_style}]", f"[{status_style}]{bar}[/{status_style}]")
            
        return table

    def __rich__(self):
        return self.generate_table()

def main():
    parser = argparse.ArgumentParser(description="Parallel Stream Frame Extractor")
    parser.add_argument("url", help="YouTube Video URL")
    parser.add_argument("--cores", type=int, default=0, help="Number of parallel streams (0 = Auto)")
    parser.add_argument("--output-video", type=str, help="Name of output video (e.g., result.mp4)")
    parser.add_argument("--output-dir", type=str, help="Directory to save the output video (filename will be title)")
    parser.add_argument("--gpu", action="store_true", help="Force GPU acceleration (NVENC/CUDA)")
    parser.add_argument("--no-gpu", action="store_true", help="Disable GPU auto-detection")
    parser.add_argument("--headless", action="store_true", help="Run in headless mode (no UI)")
    parser.add_argument("--direct", action="store_true", help="Direct Chunking Mode (Faster, skips images)")
    parser.add_argument("--force-disk", action="store_true", help="Force using disk instead of RAM even if available")
    
    args = parser.parse_args()

    # GPU Auto-detect
    if not args.no_gpu and not args.gpu:
        if has_nvidia_gpu():
            args.gpu = True

    # Initialize Logger
    global logger
    logger = UnifiedLogger(headless=args.headless)
    
    # 1. Setup
    # Detect RAM Disk
    # Safety Check: Require at least 4GB Free RAM to use SHM
    free_ram = get_free_memory_mb()
    ram_threshold = 4096 # 4GB
    
    ram_disk = Path("/dev/shm")
    use_ram_disk = False
    
    if args.force_disk:
        logger.print("[*] --force-disk enabled. Skipping RAM disk.")
    elif ram_disk.exists() and ram_disk.is_dir():
        if free_ram > ram_threshold:
            use_ram_disk = True
            base_dir = ram_disk / "video_installer_tmp"
            logger.print(f"[*] RAM Safety Check Passed ({free_ram}MB Free). Using /dev/shm.")
        else:
            logger.print(f"[!] Low RAM ({free_ram}MB < {ram_threshold}MB). Falling back to disk for safety.")
            base_dir = Path("scraper_output")
    else:
        base_dir = Path("scraper_output")

    if base_dir.exists():
        try:
            shutil.rmtree(base_dir)
        except OSError:
            pass # Might be owned by other proc
            
    base_dir.mkdir(parents=True, exist_ok=True)
    
    if args.direct:
        frames_dir = base_dir # We dump chunks directly here
    else:
        frames_dir = base_dir / "frames"
        frames_dir.mkdir(exist_ok=True)
    
    # 2. Get Info
    meta = get_video_metadata(args.url)
    video_url = meta['url']
    audio_url = meta.get('audio_url')
    duration = meta['duration']
    fps = meta.get('fps', 30)
    title = meta.get('title', 'Unknown')
    
    if not video_url:
        logger.print("[bold red][!] Could not find direct video URL.[/bold red]")
        sys.exit(1)
        
    logger.print_panel(f"[bold]Title:[/bold] {title}\n[bold]Duration:[/bold] {duration}s | [bold]FPS:[/bold] {fps}", title="Video Info", border_style="green")
    
    # Resolve Output Video Path
    if args.output_dir and not args.output_video:
        safe_title = re.sub(r'[\\/*?:"<>|]', "", title)
        args.output_video = str(Path(args.output_dir) / f"{safe_title}.mp4")
    
    # 3. Calculate Chunks and Workers
    # Chunks: Granularity (keep high for speed/seek efficiency)
    num_chunks = args.cores if args.cores > 0 else 16 
    
    # Workers: Concurrency (keep low to prevent crash)
    if args.gpu:
        max_workers = 5 # Safe limit for consumer NVIDIA GPUs (session limit)
    else:
        max_workers = 6 # Safe limit for CPU to prevent freezing
        
    chunk_duration = duration / num_chunks
    
    logger.print(f"[*] Splitting into {num_chunks} chunks.")
    logger.print(f"[*] Using {max_workers} parallel workers (Stability Mode).")
    if args.gpu:
        logger.print("[bold green][*] GPU Acceleration Enabled (NVENC/CUDA)[/bold green]")
    if args.direct:
        logger.print("[bold cyan][*] Direct Chunking Enabled (Skipping Frames)[/bold cyan]")
    
    # Dashboard Setup
    dashboard = Dashboard(num_chunks) # Dashboard shows CHUNKS, not workers
    
    def worker_callback(chunk_id, status, percent):
        if not args.headless:
            dashboard.update_worker(chunk_id, status, percent)
        elif percent == 100 or "Failed" in status:
            logger.print(f"Chunk {chunk_id}: {status}")

    tasks = []
    
    # Context Manager for Live Dashboard (or no-op)
    class DummyCtx:
        def __enter__(self): return None
        def __exit__(self, *args): pass
        
    ui_context = Live(dashboard, refresh_per_second=4) if not args.headless else DummyCtx()

    start_time_total = time.time()
    with ui_context:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for i in range(num_chunks):
                start_time = i * chunk_duration
                start_frame = int(start_time * fps)
                
                if i == num_chunks - 1:
                    current_chunk_duration = duration - start_time
                else:
                    current_chunk_duration = chunk_duration
                
                future = executor.submit(
                    extract_chunk, 
                    video_url, 
                    start_time, 
                    current_chunk_duration, 
                    start_frame, 
                    frames_dir, 
                    i,
                    fps,
                    (bool(args.output_video) if not args.direct else False), # In direct mode, we extract IS the encoding
                    args.gpu,
                    worker_callback,
                    args.direct,
                    audio_url
                )
                tasks.append(future)
                
        # Wait for completion
        for future in tasks:
            future.result()
            
    logger.print("\n[bold green][+] Extraction Complete.[/bold green]")
    if not args.direct:
        logger.print(f"[*] Frames saved to: {frames_dir}")

    # 4. Recombine Video (Fast Concat)
    # In Direct Mode, we also want to concatenate if output_video is present.
    # The logic is practically same: chunks are in base_dir (direct) or temp (frames mode)
    if args.output_video or args.direct: 
        # Note: If direct mode but no output_video, we might still have chunks sitting there. 
        # But user usually wants output. If passed output_video, we concat.
        if not args.output_video:
             logger.print("[*] No output video specified. Chunks are left in temp dir.")
             return

        logger.print(f"[cyan][*] Concatenating video segments...[/cyan]")
        output_path = Path(args.output_video).absolute()
        
        # Collect chunk files
        chunk_files = []
        for i in range(num_chunks):
            # In direct mode, files are in frames_dir (which is base_dir)
            # In frame mode, extract_chunk builds path as output_dir.parent / chunk... which is base_dir
            # So paths should be consistent: base_dir / chunk_id.mp4
            chunk_files.append(base_dir / f"chunk_{i:03d}.mp4")
            
        # Use module to concatenate
        # Use module to concatenate
        try:
            if video_recombiner.concatenate_chunks(chunk_files, output_path):
                logger.print(f"[bold green][+] Video created successfully: {output_path}[/bold green]")
                
                end_time_total = time.time()
                time_taken = end_time_total - start_time_total
                file_size_bytes = os.path.getsize(output_path)
                file_size_mb = file_size_bytes / (1024 * 1024)
                speed_mbps = file_size_mb / time_taken
                normal_time_estimate = time_taken * max_workers
                
                logger.print_panel(
                    f"[bold]File Size:[/bold] {file_size_mb:.2f} MB\n"
                    f"[bold]Time Taken:[/bold] {time_taken:.2f} seconds\n"
                    f"[bold]Effective Speed:[/bold] {speed_mbps:.2f} MB/s\n"
                    f"[bold]Normal Download Est.:[/bold] ~{normal_time_estimate:.2f} seconds (1 thread)\n"
                    f"[bold]Time Saved:[/bold] ~{normal_time_estimate - time_taken:.2f} seconds",
                    title="Performance Stats", border_style="cyan"
                )
            else:
                 logger.print("[bold red][!] Concatenation failed.[/bold red]")
        finally:
            # Aggressive Cleanup
            logger.print("[*] Cleaning up temporary chunks...")
            for chunk in chunk_files:
                try:
                    if chunk.exists():
                        chunk.unlink()
                except: pass
            
            # If using RAM disk, try to remove the dir too
            if use_ram_disk and base_dir.exists():
                try:
                    shutil.rmtree(base_dir)
                except: pass
                
            logger.print("[+] Cleanup complete.")

if __name__ == "__main__":
    main()
