// A synthetic 10 s clip (ffmpeg testsrc + sine, no real media) for the real-backend smoke
// test, written to the git-ignored e2e-real/.media/. Plain .mjs so it needs no @types/node.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = join(dirname(fileURLToPath(import.meta.url)), '.media');

export default function globalSetup() {
  mkdirSync(dir, { recursive: true });
  const out = join(dir, 'clip10.mp4');
  if (existsSync(out)) return;
  execFileSync('ffmpeg', [
    '-v', 'error', '-y',
    '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=25:duration=10',
    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=10:sample_rate=48000',
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '64k',
    '-shortest', '-movflags', '+faststart', out,
  ]);
}
