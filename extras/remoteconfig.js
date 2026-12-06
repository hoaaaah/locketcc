// Locket — ép Firebase Remote Config mở khoá (video 45s, photobooth, khung widget, caption...)
// Chạy ở http-response cho *firebaseremoteconfig*.googleapis.com

const NUM_RE = /(duration|second|max|limit|count|size|length|quota|times)/i;
const TRUE_RE = /(enabl|unlock|premium|gold|pro|plus|vip|unlimit|allow|active|is_|has_|show)/i;

// flag bổ sung nếu app chưa có key (đoán theo tên phổ biến)
const EXTRA = {
  gold: 'true',
  is_gold: 'true',
  isGold: 'true',
  premium: 'true',
  photobooth_enabled: 'true',
  photoboothEnabled: 'true',
  ai_filter_enabled: 'true',
  aiFiltersEnabled: 'true',
  max_video_duration: '45',
  maxVideoDuration: '45',
  video_duration: '45',
  videoDurationSeconds: '45',
  max_video_length: '45',
  allow_gallery_video: 'true',
  allowGalleryVideo: 'true',
  allow_mic_audio: 'true',
  caption_sets: '5',
};

let body = $response.body;
if (body) {
  try {
    const obj = JSON.parse(body);
    if (obj && obj.entries && typeof obj.entries === 'object') {
      for (const k of Object.keys(obj.entries)) {
        const e = obj.entries[k];
        if (!e || typeof e.value !== 'string') continue;
        const v = e.value.trim().toLowerCase();

        if (['false', '0', '', 'off', 'none', 'disabled'].indexOf(v) >= 0) {
          e.value = NUM_RE.test(k) ? '999' : 'true';
        } else if (/^\d+$/.test(v)) {
          const n = parseInt(v, 10);
          if (NUM_RE.test(k)) {
            const target = /video|clip/i.test(k) ? 45 : 999;
            if (n < target) e.value = String(target);
          }
        } else if (TRUE_RE.test(k) && ['locked', 'hidden'].indexOf(v) >= 0) {
          e.value = 'true';
        }
      }
      for (const k of Object.keys(EXTRA)) {
        if (!obj.entries[k]) obj.entries[k] = { value: EXTRA[k] };
      }
      body = JSON.stringify(obj);
    }
  } catch (e) {}
}

$done({ body });
