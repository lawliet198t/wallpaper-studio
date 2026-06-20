import argparse
import subprocess
import tkinter as tk
from PIL import Image, ImageTk
import os
import sys

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_video")
    parser.add_argument("output_video")
    parser.add_argument("--time", default="10", help="Time to extract frame (seconds)")
    args = parser.parse_args()

    # 1. Extract frame
    frame_path = "/tmp/watermark_frame.jpg"
    print("Extracting frame for preview...")
    subprocess.run(["ffmpeg", "-y", "-ss", args.time, "-i", args.input_video, "-vframes", "1", "-q:v", "2", frame_path], 
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    if not os.path.exists(frame_path):
        print("Error extracting frame. Make sure the video path is correct.")
        sys.exit(1)

    # 2. GUI setup
    root = tk.Tk()
    root.title("Select Watermark to Hide (Click and Drag)")
    
    img = Image.open(frame_path)
    
    # Scale image to fit screen
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    
    scale_factor = 1.0
    if img.width > screen_width or img.height > screen_height:
        scale_factor = min((screen_width - 100) / img.width, (screen_height - 100) / img.height)
        new_w = int(img.width * scale_factor)
        new_h = int(img.height * scale_factor)
        display_img = img.resize((new_w, new_h), Image.LANCZOS)
    else:
        display_img = img
        
    tk_img = ImageTk.PhotoImage(display_img)
    canvas = tk.Canvas(root, width=display_img.width, height=display_img.height, cursor="cross")
    canvas.pack()
    canvas.create_image(0, 0, anchor=tk.NW, image=tk_img)

    rect_id = None
    start_x = start_y = 0
    selected_bbox = None

    def on_button_press(event):
        nonlocal start_x, start_y, rect_id
        start_x = event.x
        start_y = event.y
        if rect_id:
            canvas.delete(rect_id)
        rect_id = canvas.create_rectangle(start_x, start_y, start_x, start_y, outline='red', width=2)

    def on_move_press(event):
        cur_x, cur_y = (event.x, event.y)
        canvas.coords(rect_id, start_x, start_y, cur_x, cur_y)

    def on_button_release(event):
        nonlocal selected_bbox
        end_x, end_y = (event.x, event.y)
        
        # Ignore tiny accidental clicks
        if abs(end_x - start_x) < 5 or abs(end_y - start_y) < 5:
            return
            
        x1 = min(start_x, end_x)
        y1 = min(start_y, end_y)
        x2 = max(start_x, end_x)
        y2 = max(start_y, end_y)
        
        # Scale back to original resolution
        orig_x = int(x1 / scale_factor)
        orig_y = int(y1 / scale_factor)
        orig_w = int((x2 - x1) / scale_factor)
        orig_h = int((y2 - y1) / scale_factor)
        
        selected_bbox = (orig_x, orig_y, orig_w, orig_h)
        print(f"Selected area: x={orig_x}, y={orig_y}, w={orig_w}, h={orig_h}")
        
        # Delay destruction slightly to let user see their box
        root.after(300, root.destroy)

    canvas.bind("<ButtonPress-1>", on_button_press)
    canvas.bind("<B1-Motion>", on_move_press)
    canvas.bind("<ButtonRelease-1>", on_button_release)

    print("=> GUI Opened! Please draw a rectangle over the watermark and release the mouse.")
    print("=> The window will close automatically once you draw the box.")
    
    # Try to bring window to front
    root.lift()
    root.attributes('-topmost', True)
    root.after_idle(root.attributes, '-topmost', False)
    
    root.mainloop()

    if not selected_bbox:
        print("No selection made. Exiting.")
        sys.exit(0)

    # 3. Calculate filter
    x, y, w, h = selected_bbox
    vid_w, vid_h = img.width, img.height
    
    # Calculate source area from the opposite side
    # If selected on the left side, take from right. If selected on right, take from left.
    src_x = vid_w - (x + w)
    
    # Construct filter_complex
    filter_complex = f"[0:v]crop=w={w}:h={h}:x={src_x}:y={y},hflip[patch]; [0:v][patch]overlay=x={x}:y={y}[v]"
    
    # 4. Run ffmpeg
    print("\nRunning FFmpeg to remove watermark and trim first 7.5s...")
    cmd = [
        "ffmpeg", "-ss", "7.5", "-i", args.input_video,
        "-filter_complex", filter_complex,
        "-map", "[v]"
    ]
    
    # Probe for audio stream safely
    probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", args.input_video]
    try:
        has_audio = subprocess.check_output(probe_cmd).decode().strip()
        if has_audio:
            cmd.extend(["-map", "0:a", "-c:a", "copy"])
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
