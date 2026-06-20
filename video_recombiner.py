#!/usr/bin/env python3
"""
High-Performance Parallel Video Recombiner
Can be used as a standalone script or imported as a module.
"""

import os
import sys
import argparse
import subprocess
import math
import shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

def encode_chunk(start_frame, duration, fps, output_file, input_pattern, start_number=None, use_gpu=False, audio_url=None, audio_start_time=0):
    """
    Encodes a chunk of frames into a video segment using FFmpeg.
    """
    if start_number is None:
        start_number = start_frame
        
    cmd = [
        "nice", "-n", "10", "ffmpeg",
        "-y",
    ]
    
    if use_gpu:
        # GPU Encoding Settings (NVENC)
        # Decode on GPU
        cmd.extend(["-c:v", "mjpeg_cuvid"]) 
        
    cmd.extend([
        "-framerate", str(fps),
        "-start_number", str(start_number),
        "-i", input_pattern,
    ])
    
    if audio_url:
        cmd.extend([
            "-ss", str(audio_start_time),
            "-t", str(duration),
            "-i", audio_url
        ])
    
    if use_gpu:
        cmd.extend([
            "-c:v", "h264_nvenc",
            "-preset", "p4", # Medium (Better Quality)
            "-cq", "19",     # Constant Quality (19 is good)
            "-pix_fmt", "yuv420p"
        ])
    else:
        # CPU Encoding Settings
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "superfast", # Slightly slower than ultrafast, much better quality
            "-crf", "23",           # Standard Quality
            "-pix_fmt", "yuv420p"
        ])
        
    cmd.extend(["-map", "0:v"])
    if audio_url:
        cmd.extend(["-map", "1:a", "-c:a", "copy"])
        
    cmd.extend([
        "-t", str(duration),
        "-hide_banner",
        "-loglevel", "error",
        str(output_file)
    ])
    
    try:
        subprocess.run(cmd, check=True)
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Encoding failed for {output_file}: {e}")
        return False

def concatenate_chunks(chunk_files, output_file):
    """
    Concatenates video chunks into a single file using FFmpeg stream copy.
    """
    # Create list file
    list_file = output_file.parent / "concat_list.txt"
    with open(list_file, "w") as f:
        for chunk in chunk_files:
            if chunk.exists():
                f.write(f"file '{chunk.absolute()}'\n")
    
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-c", "copy",
        "-hide_banner",
        "-loglevel", "error",
        str(output_file)
    ]
    
    try:
        subprocess.run(cmd, check=True)
        # Cleanup list file
        list_file.unlink()
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Concatenation failed: {e}")
        return False

def parallel_recombine(frames_dir, output_file, fps, cores=0, use_gpu=False):
    """
    Orchestrates the parallel recombination of frames in a directory.
    """
    frames_dir = Path(frames_dir)
    output_file = Path(output_file)
    
    # 1. Analyze Frames
    frames = sorted(list(frames_dir.glob("*.jpg"))) # Assuming jpg
    if not frames:
        print("[!] No frames found.")
        return False
        
    total_frames = len(frames)
    duration = total_frames / fps
    
    # 2. Setup Parallelism
    if cores == 0:
        cores = os.cpu_count()
        
    # Stability Limit
    if use_gpu:
        max_workers = 3
    else:
        max_workers = 6
        
    # If user explicitly requested more cores, warn them but allow it? 
    # Or just cap it. Let's cap it for safety unless they force it (not implemented).
    # Actually, 'cores' argument is used for CHUNKS in the scraper, but here it was used for WORKERS.
    # Let's decouple.
    
    num_chunks = cores # Use 'cores' arg as chunk count
    
    chunk_duration = duration / num_chunks
    chunk_frames = math.ceil(total_frames / num_chunks)
    
    print(f"[*] Processing {total_frames} frames ({duration:.2f}s).")
    print(f"[*] Splitting into {num_chunks} chunks.")
    print(f"[*] Using {max_workers} parallel workers (Stability Mode).")
    
    if use_gpu:
        print("[*] GPU Acceleration Enabled (NVENC)")
    
    # 3. Encode Chunks
    temp_dir = frames_dir.parent / "temp_chunks"
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir()
    
    tasks = []
    chunk_files = []
    
    # Heuristic: Check first file name
    first_file = frames[0].name
    if "frame_" in first_file and ".jpg" in first_file:
        input_pattern = str(frames_dir / "frame_%07d.jpg")
        try:
            base_start = int(''.join(filter(str.isdigit, first_file)))
        except:
            base_start = 0
    else:
        print("[!] Error: Frames must follow 'frame_%07d.jpg' pattern for now.")
        return False

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for i in range(num_chunks):
            start_frame_offset = i * chunk_frames
            abs_start_frame = base_start + start_frame_offset
            
            if i == cores - 1:
                current_duration = (total_frames - start_frame_offset) / fps
            else:
                current_duration = chunk_frames / fps
                
            chunk_file = temp_dir / f"chunk_{i:03d}.mp4"
            chunk_files.append(chunk_file)
            
            print(f"    -> Chunk {i}: Start Frame {abs_start_frame}, Duration {current_duration:.2f}s")
            
            future = executor.submit(
                encode_chunk,
                abs_start_frame,
                current_duration,
                fps,
                chunk_file,
                input_pattern,
                start_number=abs_start_frame,
                use_gpu=use_gpu
            )
            tasks.append(future)
            
    # Wait
    for future in tasks:
        future.result()
        
    print("[*] Chunks encoded. Concatenating...")
    
    # 4. Concatenate
    if concatenate_chunks(chunk_files, output_file):
        print(f"[+] Video created: {output_file}")
        # Cleanup
        shutil.rmtree(temp_dir)
        return True
    else:
        return False

def main():
    parser = argparse.ArgumentParser(description="Standalone Parallel Video Recombiner")
    parser.add_argument("frames_dir", help="Directory containing frame images")
    parser.add_argument("output_file", help="Output video file (e.g. result.mp4)")
    parser.add_argument("--fps", type=float, default=30.0, help="Frame rate")
    parser.add_argument("--cores", type=int, default=0, help="Number of cores")
    parser.add_argument("--gpu", action="store_true", help="Use GPU acceleration (NVENC)")
    
    args = parser.parse_args()
    
    parallel_recombine(args.frames_dir, args.output_file, args.fps, args.cores, args.gpu)

if __name__ == "__main__":
    main()
