// Writes guides.json next to meta.json: a temp file first, then a rename, so a
// failed run never leaves half a file behind.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const cfg = $('Config').first().json;
const { guides, guidesJson, rejected } = $input.first().json;

const dir = path.dirname(cfg.outputPath);
fs.mkdirSync(dir, { recursive: true });
const tmpPath = path.join(dir, `.guides.${crypto.randomUUID()}.tmp`);
try {
  fs.writeFileSync(tmpPath, guidesJson, 'utf8');
  fs.renameSync(tmpPath, cfg.outputPath);
} finally {
  if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
}

return [{ json: { status: 'written', outputPath: cfg.outputPath, stats: guides.stats, rejected } }];
