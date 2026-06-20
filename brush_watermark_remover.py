import argparse
import subprocess
import tkinter as tk
from PIL import Image, ImageTk, ImageDraw
import os
import sys

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_video")
    parser.add_argument("output_video")
    parser.add_argument("--time", default="10", help="Time to extract frame (seconds)")
    args = parser.parse_args()

    frame_path = "/tmp/watermark_frame.jpg"
    mask_path = "/tmp/watermark_mask.bmp"
    
    print("Extracting frame for preview...")
    subprocess.run(["ffmpeg", "-y", "-ss", args.time, "-i", args.input_video, "-vframes", "1", "-q:v", "2", frame_path], 
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    if not os.path.exists(frame_path):
        print("Error extracting frame.")
        sys.exit(1)

    root = tk.Tk()
    root.title("Brush over the watermark to hide it")
    
    img = Image.open(frame_path)
    vid_w, vid_h = img.width, img.height
    
    # We will draw the mask on a separate black image of the exact same size
    mask_img = Image.new('L', (vid_w, vid_h), color=0)
    mask_draw = ImageDraw.Draw(mask_img)

    # Scale for display if too large
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    
    # Leave room for top controls and window decorations (e.g., 150px)
    max_h = screen_height - 150
    scale_factor = 1.0
    if img.width > screen_width or img.height > max_h:
        scale_factor = min((screen_width - 50) / img.width, max_h / img.height)
        new_w = int(img.width * scale_factor)
        new_h = int(img.height * scale_factor)
        display_img = img.resize((new_w, new_h), Image.LANCZOS)
    else:
        display_img = img
        
    tk_img = ImageTk.PhotoImage(display_img)
    
    
    # Add controls AT THE TOP so they don't get cut off
    controls = tk.Frame(root)
    controls.pack(side=tk.TOP, pady=5, fill=tk.X)
    
    canvas = tk.Canvas(root, width=display_img.width, height=display_img.height, cursor="circle")
    canvas.pack(side=tk.TOP)
    canvas.create_image(0, 0, anchor=tk.NW, image=tk_img)

    # Brush size
    brush_size = 15
    has_drawn = False

    def paint(event):
        nonlocal has_drawn
        has_drawn = True
        
        # Display coordinates
        x1, y1 = (event.x - brush_size), (event.y - brush_size)
        x2, y2 = (event.x + brush_size), (event.y + brush_size)
        
        # Draw on tkinter canvas (red for visibility)
        canvas.create_oval(x1, y1, x2, y2, fill="red", outline="red")
        
        # Original coordinates
        orig_x = int(event.x / scale_factor)
        orig_y = int(event.y / scale_factor)
        orig_r = int(brush_size / scale_factor)
        
        # Draw on mask (white)
        mask_draw.ellipse(
            [orig_x - orig_r, orig_y - orig_r, orig_x + orig_r, orig_y + orig_r],
            fill=255
        )

    canvas.bind("<B1-Motion>", paint)
    canvas.bind("<ButtonPress-1>", paint)

    def apply_mask():
        root.destroy()
        
    btn_apply = tk.Button(controls, text="Apply & Process", command=apply_mask, bg="green", fg="white", font=("Arial", 12, "bold"))
    btn_apply.pack(side=tk.LEFT, padx=10)
    
    def increase_brush():
        nonlocal brush_size
        brush_size += 5
        
    def decrease_brush():
        nonlocal brush_size
        brush_size = max(5, brush_size - 5)
        
    tk.Button(controls, text="Brush +", command=increase_brush).pack(side=tk.LEFT, padx=5)
    tk.Button(controls, text="Brush -", command=decrease_brush).pack(side=tk.LEFT, padx=5)

    print("=> GUI Opened! Please PAINT over the watermark exactly.")
    print("=> Click 'Apply & Process' when done.")
    
    root.lift()
    root.attributes('-topmost', True)
    root.after_idle(root.attributes, '-topmost', False)
    
    root.mainloop()

    if not has_drawn:
        print("No mask drawn. Exiting.")
        sys.exit(0)

    # Save mask
    mask_img.save(mask_path)
    print(f"Mask saved to {mask_path}")

    # 4. Run ffmpeg with alphamerge for ultra-fast mirroring
    print("\nRunning FFmpeg to remove watermark using mirrored inpainting and trim first 7.5s...")
    
    # PERFORMANCE FIX: 
    # 1. We use hflip to mirror the exact opposite side of the video over the watermark.
    # 2. We use alphamerge + overlay which stays natively in yuv420p and runs incredibly fast,
    #    preventing the massive CPU slowdown from gbrp conversions.
    filter_complex = (
        f"movie='{mask_path}',loop=-1:size=1,format=gray,boxblur=3:3[mask]; "
        f"[0:v]hflip,format=yuva420p[mirrored]; "
        f"[mirrored][mask]alphamerge[m_alpha]; "
        f"[0:v][m_alpha]overlay=format=yuv420[v]"
    )
    
    cmd = [
        "ffmpeg", "-ss", "7.5", "-i", args.input_video,
        "-filter_complex", filter_complex,
        "-map", "[v]"
    ]
    
    probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", args.input_video]
    try:
        has_audio = subprocess.check_output(probe_cmd).decode().strip()
        if has_audio:
            cmd.extend(["-c:a", "copy"])
    except:
        pass

    # Video encoding params
    cmd.extend([
        "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "19",
        "-y", args.output_video
    ])

    print("Executing:", " ".join(cmd))
    subprocess.run(cmd)
    print(f"\n[+] Done! Saved to {args.output_video}")

if __name__ == '__main__':
    main()
