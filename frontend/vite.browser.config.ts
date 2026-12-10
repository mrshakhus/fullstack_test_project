import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// В браузерных тестах запросы подменяются без прокси и реального .env.
export default defineConfig({ plugins: [react()], envDir: false });
