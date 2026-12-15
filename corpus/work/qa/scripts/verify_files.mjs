// Original project checks, extended only for this pilot's content-addressed
// shared word directory. Narration and vocabulary checks keep their old rules.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { pathToFileURL } from 'node:url';

export function projectFileURL(projectDir) {
  return pathToFileURL(path.resolve(projectDir, 'index.html')).href;
}

export function audioFileProblem(root, rel) {
  const shared = typeof rel === 'string' && rel.match(/^\.\.\/\.\.\/assets\/shared-word-audio\/([a-f0-9]{64})\.mp3$/);
  if (shared) {
    try {
      const site = path.resolve(root, '..', '..');
      let candidate = site;
      for (const part of ['assets', 'shared-word-audio', `${shared[1]}.mp3`]) {
        if (!fs.readdirSync(candidate).includes(part)) return `missing or case-mismatched shared audio: ${rel}`;
        candidate = path.join(candidate, part);
        if (fs.lstatSync(candidate).isSymbolicLink()) return `shared audio must not be a symlink: ${rel}`;
      }
      const inside = path.relative(fs.realpathSync(site), fs.realpathSync(candidate));
      if (inside === '..' || inside.startsWith('..' + path.sep) || path.isAbsolute(inside)) return `shared audio escapes site: ${rel}`;
      if (!fs.statSync(candidate).isFile()) return `not a file: ${rel}`;
      const content = fs.readFileSync(candidate);
      if (content.length < 500) return `empty or short shared MP3: ${rel}`;
      if (crypto.createHash('sha256').update(content).digest('hex') !== shared[1]) return `shared audio hash mismatch: ${rel}`;
      return null;
    } catch (e) {
      return `${rel}: ${e.message}`;
    }
  }
  if (typeof rel !== 'string' || !rel.startsWith('assets/audio/') ||
      !rel.endsWith('.mp3') || /[\\:#?%]/.test(rel) || rel.split('/').some(p => !p || p.startsWith('.') || p === '__pycache__') || path.posix.basename(rel).startsWith('qa-')) {
    return `invalid local MP3 path: ${JSON.stringify(rel)}`;
  }
  try {
    let candidate = root;
    for (const part of rel.split('/')) {
      if (!fs.readdirSync(candidate).includes(part)) return `missing or case-mismatched: ${rel}`;
      candidate = path.join(candidate, part);
      if (fs.lstatSync(candidate).isSymbolicLink()) return `symlink is not a portable packaged asset: ${rel}`;
    }
    const inside = path.relative(fs.realpathSync(root), fs.realpathSync(candidate));
    if (inside === '..' || inside.startsWith('..' + path.sep) || path.isAbsolute(inside)) return `path escapes project: ${rel}`;
    const stat = fs.statSync(candidate);
    if (!stat.isFile() || stat.size === 0) return `not a non-empty file: ${rel}`;
    return null;
  } catch (e) {
    return `${rel}: ${e.message}`;
  }
}

export function expectedNarrations(data) {
  return [...data.warmup.map(w => `warm_${w.id}`), ...data.sections.flatMap(s => s.paras.map((_, i) => `sec_${s.id}_${i}`))];
}

export function expectedLocalClips(data, keys = expectedNarrations(data)) {
  return [...keys.map(k => `assets/audio/${k}.mp3`), ...data.vocab.map(v => `assets/audio/vocab_${v.id.replace(/ /g, '_')}.mp3`)];
}
