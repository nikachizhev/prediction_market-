import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router-dom';
import { ToastProvider } from './components/Toast';
import { router } from './router';
import { SessionProvider } from './session';
import { tg } from './telegram';
import { waitForTelegram } from './startup';
import { useThemeSync } from './theme';
import '@fontsource/cormorant-garamond/cyrillic-600.css';
import '@fontsource/cormorant-garamond/cyrillic-700.css';
import '@fontsource/cormorant-garamond/latin-600.css';
import '@fontsource/cormorant-garamond/latin-700.css';
import '@fontsource/inter/cyrillic-400.css';
import '@fontsource/inter/cyrillic-500.css';
import '@fontsource/inter/cyrillic-600.css';
import '@fontsource/inter/cyrillic-700.css';
import '@fontsource/inter/latin-400.css';
import '@fontsource/inter/latin-500.css';
import '@fontsource/inter/latin-600.css';
import '@fontsource/inter/latin-700.css';
import './styles.css';

function App() {
  useThemeSync();
  return (
    <SessionProvider>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </SessionProvider>
  );
}

async function start() {
  const available = await waitForTelegram(document.querySelector<HTMLScriptElement>('#telegram-sdk'));
  const telegramLaunch = new URLSearchParams(location.hash.slice(1)).has('tgWebAppData');
  if (!available && telegramLaunch) {
    const panel = document.getElementById('startup')!;
    panel.querySelector('p')!.textContent =
      'Не загрузилась библиотека Telegram. Проверьте соединение и откройте приложение ещё раз.';
    panel.querySelector('button')!.hidden = false;
    return;
  }

  tg.ready();
  tg.expand();
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void start();
