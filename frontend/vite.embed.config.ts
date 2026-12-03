import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: './',
  build: {
    outDir: 'C:/xampp/htdocs/ibid/assets/mygpt-report',
    emptyOutDir: true,
    rollupOptions: {
      input: path.resolve(__dirname, 'embed.html')
    }
  }
})

