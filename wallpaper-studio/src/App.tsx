import { useState, useEffect, useRef } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { open } from '@tauri-apps/plugin-dialog';
import './index.css';

const PALETTE = ["7f77dd", "378ADD", "888780", "639922", "1D9E75", "e24b4a", "e07a5f", "81b29a", "f2cc8f"];

function pseudoRandomColor(str: string) {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = str.charCodeAt(i) + ((hash << 5) - hash);
  }
  return '#' + PALETTE[Math.abs(hash) % PALETTE.length];
}

function hexToRgba(hex: string, alpha: number) {
  const cleanHex = hex.replace('#', '');
  if (cleanHex.length !== 6) return `rgba(0,0,0,${alpha})`;
  const r = parseInt(cleanHex.substring(0, 2), 16);
  const g = parseInt(cleanHex.substring(2, 4), 16);
  const b = parseInt(cleanHex.substring(4, 6), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

function useBlobUrl(filePath?: string | null, mimeType: string = 'application/octet-stream'): string {
  const [blobUrl, setBlobUrl] = useState<string>('');

  useEffect(() => {
    if (!filePath) {
      setBlobUrl('');
      return;
    }
    
    let isMounted = true;
    let url = '';

    invoke<Uint8Array>('read_file_bytes', { path: filePath })
      .then(bytes => {
        if (!isMounted) return;
        const blob = new Blob([bytes as unknown as BlobPart], { type: mimeType });
        url = URL.createObjectURL(blob);
        setBlobUrl(url);
      })
      .catch(err => console.error("Failed to read file via backend", filePath, err));

    return () => {
      isMounted = false;
      if (url) {
        URL.revokeObjectURL(url);
      }
    };
  }, [filePath, mimeType]);

  return blobUrl;
}

interface VideoItem {
  id: string;
  name: string;
  path: string;
  thumbPath: string;
  previewPath?: string;
  sizeMB: number;
  color: string;
  sourceUrl?: string;
}

type ProcessedVideoMeta = {
  thumb_path?: string;
  preview_path?: string | null;
  color?: string;
};

function extractFileName(path: string) {
  return path.split('/').pop()?.replace(/\.[^/.]+$/, "") || "Unknown Video";
}

async function processVideoForLibrary(videoPath: string, fallbackName: string) {
  const fallbackColor = pseudoRandomColor(fallbackName);
  try {
    const metaJson = await invoke<string>('process_video', { videoPath });
    const meta = JSON.parse(metaJson) as ProcessedVideoMeta;
    return {
      thumbPath: meta.thumb_path || "",
      previewPath: meta.preview_path || undefined,
      color: meta.color || fallbackColor
    };
  } catch (err) {
    console.warn("Video processing failed, using fallback card art:", err);
    return {
      thumbPath: "",
      previewPath: undefined,
      color: fallbackColor
    };
  }
}

export default function App() {
  const [library, setLibrary] = useState<VideoItem[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<VideoItem | null>(null);
  const [playingVideoId, setPlayingVideoId] = useState<string | null>(null);
  const [urlOpen, setUrlOpen] = useState(false);
  const [urlValue, setUrlValue] = useState("");
  const [fps, setFps] = useState(30);
  const [scale, setScale] = useState(100);
  const [pauseFs, setPauseFs] = useState(true);
  const [loopPlay, setLoopPlay] = useState(true);
  const [isFetching, setIsFetching] = useState(false);

  useEffect(() => {
    loadLibrary();
  }, []);

  async function loadLibrary() {
    try {
      const data = await invoke<string>('load_library');
      const parsed = JSON.parse(data);
      setLibrary(parsed);
    } catch (e) {
      console.log("No existing library found or error reading.");
    }
  }

  async function saveLibrary(newLib: VideoItem[]) {
    try {
      await invoke('save_library', { libraryJson: JSON.stringify(newLib) });
      setLibrary(newLib);
    } catch (e) {
      console.error("Failed to save library:", e);
      alert("Failed to save library: " + String(e));
    }
  }

  async function handleImport() {
    const selected = await open({
      multiple: false,
      filters: [{ name: 'Videos', extensions: ['mp4', 'mkv', 'webm'] }]
    });
    if (!selected) return;
    
    const path = typeof selected === 'string' ? selected : (selected as any).path;
    if (!path) return;

    try {
      const name = extractFileName(path);
      const meta = await processVideoForLibrary(path, name);
      
      const newItem: VideoItem = {
        id: Date.now().toString(),
        name,
        path,
        thumbPath: meta.thumbPath,
        previewPath: meta.previewPath,
        sizeMB: 0,
        color: meta.color
      };

      await saveLibrary([...library, newItem]);
    } catch (err) {
      console.error("Error adding video:", err);
      alert("Error processing video: " + String(err));
    }
  }

  async function handleFetch() {
    if (!urlValue) return;
    setIsFetching(true);
    try {
      const downloadedPath = await invoke<string>('download_video_url', { url: urlValue });
      const name = extractFileName(downloadedPath) || "Downloaded Video";
      const meta = await processVideoForLibrary(downloadedPath, name);
      
      const newItem: VideoItem = {
        id: Date.now().toString(),
        name,
        path: downloadedPath,
        thumbPath: meta.thumbPath,
        previewPath: meta.previewPath,
        sizeMB: 0,
        color: meta.color,
        sourceUrl: urlValue
      };

      await saveLibrary([...library, newItem]);
      setUrlValue("");
      setUrlOpen(false);
    } catch (err) {
      console.error("Error fetching video:", err);
      alert("Error fetching video: " + String(err));
    } finally {
      setIsFetching(false);
    }
  }

  async function togglePlay() {
    if (!selectedVideo) return;
    
    if (playingVideoId === selectedVideo.id) {
      try {
        await invoke('stop_wallpaper');
        setPlayingVideoId(null);
      } catch(e) { console.error("Error stopping", e); }
    } else {
      try {
        await invoke('play_wallpaper', { 
          videoPath: selectedVideo.path, 
          tps: fps, 
          scale: scale, 
          pauseFs: pauseFs, 
          loopPlay: loopPlay 
        });
        setPlayingVideoId(selectedVideo.id);
      } catch(e) { console.error("Error playing", e); }
    }
  }

  const urlHintColor = urlValue.includes('youtube.com') || urlValue.includes('youtu.be') ? '#9fe1cb' : (urlValue.length > 0 ? '#b5d4f4' : '#6b6f7d');
  const urlHintIconColor = urlValue.includes('youtube.com') || urlValue.includes('youtu.be') ? '#1d9e75' : (urlValue.length > 0 ? '#378ADD' : '#6b6f7d');
  const urlHintText = urlValue.includes('youtube.com') || urlValue.includes('youtu.be') ? 'will use yt-dlp' : (urlValue.length > 0 ? 'will use wget' : 'awaiting input');

  const selectedColor = selectedVideo?.color || '#534ab7';
  const rightPanelHighlight = (selectedVideo && playingVideoId === selectedVideo.id) ? '#e24b4a' : selectedColor;

  return (
    <div style={{ width: '100vw', height: '100vh', display: 'flex', flexDirection: 'column', backgroundColor: '#0a0b0f' }}>
      
      {/* Top Bar */}
      <div style={{ margin: '18px', marginBottom: 0, borderRadius: 'var(--border-radius-md) var(--border-radius-md) 0 0', border: '0.5px solid #23262f', borderBottom: 'none', overflow: 'hidden', display: 'flex', alignItems: 'center', gap: '10px', padding: '12px 16px', background: 'linear-gradient(180deg, #14161e, #11131a)' }}>
        <div style={{ width: '26px', height: '26px', borderRadius: '8px', background: 'linear-gradient(135deg, #7f77dd, #534ab7)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <i className="ti ti-video" style={{ fontSize: '15px', color: '#fff' }}></i>
        </div>
        <span style={{ fontWeight: 500, fontSize: '14px', color: '#fff' }}>Wallpaper studio</span>
        <span style={{ fontSize: '11px', color: '#6b6f7d', border: '0.5px solid #2a2d38', padding: '1px 7px', borderRadius: '5px' }}>X11</span>
        <div style={{ flex: 1 }}></div>

        <button className="btn-hover" onClick={handleImport} style={{ display: 'flex', alignItems: 'center', gap: '6px', padding: '7px 12px', fontSize: '13px', background: '#1a1d27', border: '0.5px solid #2a2d38', color: '#c9cbd4', borderRadius: '8px', cursor: 'pointer' }}>
          <i className="ti ti-folder-plus" style={{ fontSize: '16px' }}></i>
          Import file
        </button>
        <button className="primary-btn-hover" onClick={() => setUrlOpen(!urlOpen)} style={{ display: 'flex', alignItems: 'center', gap: '6px', padding: '7px 14px', fontSize: '13px', background: 'linear-gradient(135deg,#7f77dd,#534ab7)', border: 'none', color: '#fff', borderRadius: '8px', cursor: 'pointer' }}>
          <i className="ti ti-link" style={{ fontSize: '16px' }}></i>
          Add from URL
        </button>
      </div>

      {/* Slide-down URL Bar */}
      <div style={{ margin: '0 18px', maxHeight: urlOpen ? '60px' : '0', overflow: 'hidden', transition: 'max-height .25s ease', background: '#14161e', borderLeft: '0.5px solid #23262f', borderRight: '0.5px solid #23262f', borderBottom: urlOpen ? '0.5px solid #23262f' : 'none' }}>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', padding: '12px 16px' }}>
          <i className="ti ti-link" style={{ fontSize: '16px', color: '#6b6f7d' }}></i>
          <input 
            value={urlValue}
            onChange={(e) => setUrlValue(e.target.value)}
            disabled={isFetching}
            type="text" 
            placeholder="Paste a YouTube or direct video URL" 
            style={{ flex: 1, height: '32px', fontSize: '13px', background: '#0d0e13', border: '0.5px solid #2a2d38', color: '#e8e9ed', borderRadius: '7px', padding: '0 10px', opacity: isFetching ? 0.5 : 1 }} 
          />
          <span style={{ fontSize: '11px', color: urlHintColor, whiteSpace: 'nowrap', display: 'flex', alignItems: 'center', gap: '5px' }}>
            <i className="ti ti-point" style={{ fontSize: '12px', color: urlHintIconColor }}></i>
            {urlHintText}
          </span>
          <button className="btn-hover" onClick={() => setUrlOpen(false)} disabled={isFetching} style={{ padding: '6px 12px', fontSize: '13px', background: '#1a1d27', border: '0.5px solid #2a2d38', color: '#c9cbd4', borderRadius: '7px', cursor: isFetching ? 'wait' : 'pointer', opacity: isFetching ? 0.5 : 1 }}>Cancel</button>
          <button className="primary-btn-hover" onClick={handleFetch} disabled={isFetching} style={{ padding: '6px 14px', fontSize: '13px', background: isFetching ? '#2a2d38' : 'linear-gradient(135deg,#1d9e75,#0f6e56)', border: 'none', color: isFetching ? '#6b6f7d' : '#fff', borderRadius: '7px', cursor: isFetching ? 'wait' : 'pointer' }}>
            {isFetching ? 'Fetching...' : 'Fetch'}
          </button>
        </div>
      </div>

      {/* Main Content Area */}
      <div style={{ margin: '0 18px 18px 18px', background: '#11131a', borderRadius: urlOpen ? '0 0 var(--border-radius-md) var(--border-radius-md)' : '0 0 var(--border-radius-md) var(--border-radius-md)', border: '0.5px solid #23262f', borderTop: urlOpen ? 'none' : '0.5px solid #23262f', flex: 1, display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 252px', overflow: 'hidden' }}>
        
        {/* Left Library Pane */}
        <div style={{ borderRight: '0.5px solid #23262f', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '9px 16px', borderBottom: '0.5px solid #23262f' }}>
            <i className="ti ti-search" style={{ fontSize: '15px', color: '#6b6f7d' }}></i>
            <input type="text" placeholder="Filter library" style={{ flex: 1, height: '26px', fontSize: '12px', background: 'transparent', border: 'none', color: '#c9cbd4' }} />
            <span style={{ fontSize: '11px', color: '#6b6f7d' }}>{library.length} videos</span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: '12px', padding: '14px 16px', flex: 1, alignContent: 'start', overflowY: 'auto' }}>
            {library.map(video => {
              const isSelected = selectedVideo?.id === video.id;
              const isCurrentlyPlaying = playingVideoId === video.id;
              const cardAccent = video.color || '#534ab7';
              const borderCol = isSelected ? cardAccent : hexToRgba(cardAccent, 0.42);
              const shadow = isSelected
                ? `0 0 0 1px ${hexToRgba(cardAccent, 0.35)}, 0 0 0 4px ${hexToRgba(cardAccent, 0.18)}, 0 18px 34px ${hexToRgba(cardAccent, 0.14)}`
                : `0 0 0 1px ${hexToRgba(cardAccent, 0.12)}, 0 12px 26px rgba(0,0,0,0.2)`;
              const isActive = isCurrentlyPlaying;
              
              const sourceStr = video.sourceUrl || video.path;
              const sourceLabel = sourceStr.includes('youtube.com') || sourceStr.includes('youtu.be') ? 'youtube' : (sourceStr.startsWith('http') ? 'wget' : 'local file');

              return (
                <div 
                  key={video.id}
                  className="card-hover-effect"
                  onClick={() => {
                    if (!isSelected) {
                      setSelectedVideo(video);
                    }
                  }}
                  style={{ borderRadius: '10px', overflow: 'hidden', cursor: 'pointer', background: '#14161e', border: `1.5px solid ${borderCol}`, boxShadow: shadow, position: 'relative' }}
                >
                  <VideoPreview thumbPath={video.thumbPath} previewPath={video.previewPath} isActive={isActive} accentColor={cardAccent} sourceLabel={sourceLabel} />
                  <div style={{ padding: '8px 10px' }}>
                    <p style={{ margin: 0, fontWeight: 500, fontSize: '12px', color: '#fff', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{video.name}</p>
                    <p style={{ margin: '2px 0 0', fontSize: '11px', color: '#8b8e9a' }}>{sourceLabel}</p>
                  </div>
                </div>
              );
            })}

            <div onClick={handleImport} className="add-card-hover" style={{ border: '1.5px dashed #2a2d38', borderRadius: '10px', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '6px', color: '#6b6f7d', cursor: 'pointer', minHeight: '144px' }}>
              <i className="ti ti-plus" style={{ fontSize: '22px' }}></i>
              <span style={{ fontSize: '11px' }}>Add video</span>
            </div>

          </div>
        </div>

        {/* Right Settings Pane */}
        <div style={{ padding: '18px 16px', background: '#0d0e13', display: 'flex', flexDirection: 'column', overflow: 'hidden', minHeight: 0 }}>
          <div style={{ fontSize: '13px', fontWeight: 500, color: '#e8e9ed', marginBottom: '16px', flexShrink: 0 }}>Selection properties</div>
          
          {selectedVideo ? (
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
              <div style={{ width: '100%', height: '110px', borderRadius: '8px', overflow: 'hidden', position: 'relative', marginBottom: '16px', background: '#1a1430', boxShadow: `0 0 16px ${hexToRgba(selectedColor, 0.2)}`, flexShrink: 0 }}>
                <VideoPreview 
                  thumbPath={selectedVideo.thumbPath} 
                  previewPath={selectedVideo.previewPath}
                  isActive={playingVideoId === selectedVideo.id} 
                  accentColor={selectedColor} 
                  sourceLabel="" 
                  alwaysPlay={true}
                />
                <div style={{ position: 'absolute', inset: 0, background: 'linear-gradient(180deg, transparent 40%, rgba(0,0,0,0.8))', pointerEvents: 'none', zIndex: 3 }}></div>
                <div style={{ position: 'absolute', bottom: '8px', left: '8px', right: '8px', zIndex: 4, pointerEvents: 'none' }}>
                  <p style={{ margin: 0, fontWeight: 500, fontSize: '12px', color: '#fff', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{selectedVideo.name}</p>
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px', flex: 1, overflowY: 'auto', paddingRight: '4px', paddingBottom: '16px', minHeight: 0 }}>
                
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <label style={{ fontSize: '12px', color: '#c9cbd4' }}>Target FPS</label>
                  <span style={{ fontSize: '12px', color: '#8b8e9a' }}>{fps}</span>
                </div>
                <input type="range" min="15" max="60" value={fps} onChange={e => setFps(parseInt(e.target.value))} style={{ width: '100%', margin: 0 }} className="custom-slider" />

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <label style={{ fontSize: '12px', color: '#c9cbd4' }}>Scale / resolution</label>
                  <span style={{ fontSize: '12px', color: '#8b8e9a' }}>{scale}%</span>
                </div>
                <input type="range" min="50" max="100" step="10" value={scale} onChange={e => setScale(parseInt(e.target.value))} style={{ width: '100%', margin: 0 }} className="custom-slider" />

                <ToggleSwitch label="Pause on fullscreen" desc="Save resources" checked={pauseFs} onChange={setPauseFs} />
                <ToggleSwitch label="Loop playlist" desc="Repeat selected" checked={loopPlay} onChange={setLoopPlay} />
              </div>

              <button 
                onClick={togglePlay}
                style={{ 
                  marginTop: 'auto', flexShrink: 0, width: '100%', padding: '10px 0', fontSize: '13px', fontWeight: 500, 
                  background: (playingVideoId === selectedVideo.id) ? 'linear-gradient(135deg,#e24b4a,#a32d2d)' : `linear-gradient(135deg, ${selectedColor}, ${hexToRgba(selectedColor, 0.7)})`, 
                  border: 'none', color: '#fff', borderRadius: '8px', cursor: 'pointer',
                  boxShadow: `0 4px 12px ${hexToRgba(rightPanelHighlight, 0.4)}`,
                  transition: 'background 0.2s, box-shadow 0.2s'
                }}>
                <i className={`ti ${(playingVideoId === selectedVideo.id) ? 'ti-player-stop' : 'ti-player-play'}`} style={{ marginRight: '6px' }}></i>
                {(playingVideoId === selectedVideo.id) ? 'Stop wallpaper' : 'Set as wallpaper'}
              </button>

            </div>
          ) : (
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', color: '#6b6f7d' }}>
              <i className="ti ti-click" style={{ fontSize: '32px', marginBottom: '8px' }}></i>
              <span style={{ fontSize: '12px' }}>Select a video</span>
            </div>
          )}

        </div>
      </div>
    </div>
  );
}

function ToggleSwitch({ label, desc, checked, onChange }: { label: string, desc: string, checked: boolean, onChange: (v: boolean) => void }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
      <div>
        <div style={{ fontSize: '12px', color: '#c9cbd4' }}>{label}</div>
        <div style={{ fontSize: '10px', color: '#6b6f7d' }}>{desc}</div>
      </div>
      <div 
        onClick={() => onChange(!checked)}
        style={{ 
          width: '36px', height: '21px', borderRadius: '11px', 
          background: checked ? 'linear-gradient(135deg,#1d9e75,#0f6e56)' : '#2a2d38', 
          position: 'relative', cursor: 'pointer',
          transition: 'background 0.2s'
        }}
      >
        <div style={{ 
          width: '17px', height: '17px', borderRadius: '50%', background: '#fff', 
          position: 'absolute', top: '2px', left: checked ? '17px' : '2px',
          transition: 'left 0.2s ease-in-out', boxShadow: '0 1px 3px rgba(0,0,0,0.3)'
        }}></div>
      </div>
    </div>
  );
}

function useInView(options: IntersectionObserverInit = {}) {
  const [inView, setInView] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      setInView(entry.isIntersecting);
    }, options);
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [options.root, options.rootMargin, options.threshold]);
  return { ref, inView };
}

function VideoPreview({ thumbPath, previewPath, isActive, accentColor, sourceLabel, alwaysPlay = false }: { thumbPath?: string, previewPath?: string, isActive: boolean, accentColor: string, sourceLabel: string, alwaysPlay?: boolean }) {
  const { ref, inView } = useInView({ rootMargin: '300px' });
  const [hasBeenInView, setHasBeenInView] = useState(alwaysPlay);
  
  useEffect(() => {
    if (inView) setHasBeenInView(true);
  }, [inView]);

  const [shouldLoadVideo, setShouldLoadVideo] = useState(alwaysPlay || isActive);
  const [hovered, setHovered] = useState(false);

  useEffect(() => {
    if (alwaysPlay || isActive || hovered) {
      setShouldLoadVideo(true);
    } else {
      setShouldLoadVideo(false);
    }
  }, [hovered, isActive, alwaysPlay]);

  const thumbUrl = useBlobUrl(hasBeenInView ? thumbPath : null, 'image/jpeg');
  const previewSrc = useBlobUrl(shouldLoadVideo ? previewPath : null, 'video/mp4');
  const videoRef = useRef<HTMLVideoElement>(null);
  const [thumbFailed, setThumbFailed] = useState(false);
  const shouldPlay = alwaysPlay || hovered;
  const mediaVisible = shouldPlay;
  const blurOpacity = shouldPlay ? 0.18 : 0.82;
  const tintOpacity = shouldPlay ? 0.14 : 0.36;

  useEffect(() => {
    if (!videoRef.current) return;
    const video = videoRef.current;

    if (shouldPlay && previewSrc) {
      video.currentTime = 0;
      video.play().catch(err => console.debug("Hover preview play blocked", err));
    } else {
      video.pause();
      video.currentTime = 0;
    }
  }, [shouldPlay, previewSrc]);

  return (
    <div 
      ref={ref}
      className="thumb" 
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{ position: 'relative', height: '100%', minHeight: '92px', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center', background: `linear-gradient(180deg, ${hexToRgba(accentColor, 0.34)}, #11131a)` }}
    >
      <div
        style={{
          position: 'absolute',
          inset: -26,
          backgroundImage: thumbUrl && !thumbFailed ? `url(${thumbUrl})` : 'none',
          backgroundSize: 'cover',
          backgroundPosition: 'center',
          filter: 'blur(28px) saturate(1.15) brightness(0.55)',
          opacity: blurOpacity,
          transform: shouldPlay ? 'scale(1.04)' : 'scale(1.08)',
          transition: 'opacity 0.24s ease, transform 0.24s ease',
          zIndex: 0
        }}
      ></div>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at 30% 20%, ${hexToRgba(accentColor, 0.38)}, transparent 55%), linear-gradient(180deg, ${hexToRgba(accentColor, 0.16)}, rgba(0,0,0,0.15))`,
          opacity: tintOpacity,
          transition: 'opacity 0.24s ease',
          zIndex: 0
        }}
      ></div>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          backdropFilter: 'blur(12px) saturate(125%)',
          background: `linear-gradient(180deg, ${hexToRgba(accentColor, 0.16)}, rgba(10,11,15,0.08))`,
          opacity: shouldPlay ? 0.06 : 0.26,
          transition: 'opacity 0.24s ease',
          zIndex: 0
        }}
      ></div>

      <div style={{ position: 'absolute', inset: 0, zIndex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        {previewSrc && (
          <video
            ref={videoRef}
            src={previewSrc}
            muted
            playsInline
            preload={shouldPlay ? 'auto' : 'metadata'}
            autoPlay={shouldPlay}
            loop
            poster={thumbUrl}
            onCanPlay={() => {
              if (shouldPlay && videoRef.current) {
                videoRef.current.play().catch(err => console.debug("CanPlay preview blocked", err));
              }
            }}
            onError={() => console.error("Preview video failed to load")}
            style={{ position: 'absolute', width: '100%', height: '100%', objectFit: 'cover', opacity: mediaVisible ? 1 : 0, transition: 'opacity 0.24s ease-in-out', zIndex: 2 }}
          />
        )}

        {thumbUrl && !thumbFailed ? (
          <img 
            src={thumbUrl}
            onError={() => setThumbFailed(true)}
            style={{ position: 'absolute', width: '100%', height: '100%', objectFit: 'cover', opacity: shouldPlay ? 0 : 1, transition: 'opacity 0.24s ease-in-out', pointerEvents: 'none', zIndex: 1 }} 
          />
        ) : (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#c9cbd4',
              opacity: shouldPlay ? 0 : 1,
              transition: 'opacity 0.24s ease-in-out',
              zIndex: 1
            }}
          >
            <div style={{ width: '68px', height: '68px', borderRadius: '18px', display: 'flex', alignItems: 'center', justifyContent: 'center', background: hexToRgba(accentColor, 0.24), border: `1px solid ${hexToRgba(accentColor, 0.28)}`, boxShadow: `0 0 24px ${hexToRgba(accentColor, 0.12)}` }}>
              <i className="ti ti-video" style={{ fontSize: '28px', color: '#fff', opacity: 0.9 }}></i>
            </div>
          </div>
        )}
      </div>

      {sourceLabel === 'youtube' && (
        <div style={{ position: 'absolute', top: '6px', left: '6px', zIndex: 3, background: 'rgba(0,0,0,0.55)', padding: '2px 5px', borderRadius: '5px' }}>
          <i className="ti ti-brand-youtube" style={{ fontSize: '11px', color: '#ff6b6b' }}></i>
        </div>
      )}
      
      {isActive && (
        <div style={{ position: 'absolute', top: '6px', left: sourceLabel === 'youtube' ? '28px' : '6px', zIndex: 3, background: hexToRgba(accentColor, 0.92), color: '#fff', fontSize: '9px', padding: '2px 6px', borderRadius: '5px', display: 'flex', alignItems: 'center', gap: '4px', boxShadow: `0 0 10px ${hexToRgba(accentColor, 0.6)}` }}>
          <span style={{ width: '5px', height: '5px', borderRadius: '50%', background: '#fff', display: 'inline-block', animation: 'pulse 1.4s ease-in-out infinite' }}></span>
          playing
        </div>
      )}
    </div>
  );
}
