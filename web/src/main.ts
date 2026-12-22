import './styles/tokens.css';
import './styles/app.css';
import './styles/print.css';
import { MaruNoteWebApp } from './ui/app';

const root = document.getElementById('app');
if (root) {
  const app = new MaruNoteWebApp(root);
  void app.init();
}

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      // Service worker optional when previewing in restricted origins
    });
  });
}
