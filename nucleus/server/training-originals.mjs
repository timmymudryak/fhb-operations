import { createHash } from 'node:crypto';
import { lstatSync, readFileSync } from 'node:fs';
import { basename, extname, join } from 'node:path';
import { HttpError } from './data.mjs';

const mediaTypes = {
  '.pdf': 'application/pdf',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
};

export function trainingOriginals(system, user, requestedId) {
  if (user.role !== 'admin') throw new HttpError(403, 'Administrator access is required for the source archive.');
  const root = join(system, 'source-archive', 'acquisitions-onboarding');
  let items;
  try {
    items = JSON.parse(readFileSync(join(root, 'Source-Manifest.json'), 'utf8'));
  } catch {
    throw new HttpError(409, 'Restore the original training archive to open these files.');
  }
  if (requestedId === undefined) {
    return items.map(item => ({name: item.path, bytes: item.bytes, id: item.sha256}));
  }
  const item = items.find(record => record.sha256 === requestedId);
  if (!item || !/^[a-f0-9]{64}$/.test(requestedId)) throw new HttpError(404, 'Unknown original resource.');
  const file = join(root, 'resources', requestedId);
  const stat = lstatSync(file, {throwIfNoEntry: false});
  if (!stat?.isFile() || stat.size !== item.bytes) throw new HttpError(409, 'Restore the verified original resource.');
  const bytes = readFileSync(file);
  if (createHash('sha256').update(bytes).digest('hex') !== requestedId) throw new HttpError(409, 'This file differs from the original training manifest.');
  const name = basename(item.path);
  return {bytes, name, type: mediaTypes[extname(name).toLowerCase()] || 'application/octet-stream'};
}
