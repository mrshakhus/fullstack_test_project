import { execFileSync } from 'node:child_process';
import { fileURLToPath, URL } from 'node:url';
import { createClient } from '@hey-api/openapi-ts';

const backendDir = new URL('../../backend/', import.meta.url);
const python = fileURLToPath(new URL('.venv/bin/python', backendDir));
const exportSchema = [
  'import json',
  'from app.main import create_app',
  'print(json.dumps(create_app().openapi()))',
].join('\n');
const schema = execFileSync(python, ['-B', '-c', exportSchema], {
  cwd: backendDir,
  encoding: 'utf8',
  timeout: 30_000,
});

const results = await createClient({
  input: JSON.parse(schema),
  interactive: false,
  logs: { file: false },
  output: {
    path: fileURLToPath(new URL('../src/shared/api/generated', import.meta.url)),
    clean: false,
    entryFile: false,
  },
  plugins: ['@hey-api/typescript'],
});

if (results.length !== 1) {
  throw new Error('Не удалось сгенерировать типы из схемы FastAPI.');
}
