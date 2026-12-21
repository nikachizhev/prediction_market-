// The SDK may have finished before this module, or still be in flight.
export function waitForTelegram(script: HTMLScriptElement | null): Promise<boolean> {
  if (window.Telegram?.WebApp) return Promise.resolve(true);
  if (!script || script.dataset.failed) return Promise.resolve(false);

  return new Promise((resolve) => {
    const loaded = () => finish(!!window.Telegram?.WebApp);
    const failed = () => finish(false);
    const timeout = setTimeout(failed, 8000);
    function finish(ok: boolean) {
      clearTimeout(timeout);
      script?.removeEventListener('load', loaded);
      script?.removeEventListener('error', failed);
      resolve(ok);
    }
    script.addEventListener('load', loaded);
    script.addEventListener('error', failed);
  });
}
