// Generates synthetic test videos (ffmpeg testsrc + silent audio, no real media) into the
// git-ignored e2e/.media/ directory. Plain .mjs so it needs no @types/node.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = join(dirname(fileURLToPath(import.meta.url)), '.media');

/** name → seconds. long = 3:10 (over the 3-minute limit); short = 4 s. */
const VIDEOS = { 'long.mp4': 190, 'short.mp4': 4 };

export default function globalSetup() {
  mkdirSync(dir, { recursive: true });
  for (const [name, d] of Object.entries(VIDEOS)) {
    const out = join(dir, name);
    if (existsSync(out)) continue;
    execFileSync('ffmpeg', [
      '-v', 'error', '-y',
      '-f', 'lavfi', '-i', `testsrc=size=64x64:rate=2:duration=${d}`,
      '-f', 'lavfi', '-i', `anullsrc=r=8000:cl=mono:d=${d}`, // silent: tests must not be audible
      // CBR video keeps the size predictable (~4 KB/s) now that the audio is silent.
      '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-b:v', '32k', '-minrate', '32k', '-maxrate', '32k',
      '-bufsize', '64k', '-x264-params', 'nal-hrd=cbr', '-c:a', 'aac', '-b:a', '16k',
      '-shortest', '-movflags', '+faststart', out,
    ]);
  }
}
