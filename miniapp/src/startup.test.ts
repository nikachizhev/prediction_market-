import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './api';
import { waitForTelegram } from './startup';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function sdk() {
  vi.stubGlobal('window', {});
  return Object.assign(new EventTarget(), { dataset: {} }) as HTMLScriptElement;
}

describe('Telegram SDK startup', () => {
  it('handles an already loaded SDK', async () => {
    const script = sdk();
    vi.stubGlobal('window', { Telegram: { WebApp: {} } });
    expect(await waitForTelegram(script)).toBe(true);
  });

  it('waits for the SDK before login', async () => {
    vi.useFakeTimers();
    const script = sdk();
    const result = waitForTelegram(script);
    vi.stubGlobal('window', { Telegram: { WebApp: {} } });
    script.dispatchEvent(new Event('load'));
    expect(await result).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('handles errors before and after listeners attach', async () => {
    const script = sdk();
    const result = waitForTelegram(script);
    script.dispatchEvent(new Event('error'));
    expect(await result).toBe(false);
    script.dataset.failed = '1';
    expect(await waitForTelegram(script)).toBe(false);
  });

  it('stops waiting for an unresponsive SDK', async () => {
    vi.useFakeTimers();
    const result = waitForTelegram(sdk());
    await vi.advanceTimersByTimeAsync(8000);
    expect(await result).toBe(false);
  });
});

describe('bounded requests', () => {
  it('aborts a stuck session only once and allows a fresh manual attempt', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn().mockReturnValueOnce(new Promise(() => {}));
    vi.stubGlobal('fetch', fetch);
    const pending = expect(api.session('m42')).rejects.toThrow('15 секунд');
    await vi.advanceTimersByTimeAsync(15000);
    await pending;
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
    const user = { me: { id: 1 }, granted: [], new_account: false };
    fetch.mockResolvedValueOnce(new Response(JSON.stringify(user)));
    expect(await api.session('m42')).toEqual(user);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ start_param: 'm42' });
    expect(fetch.mock.calls[1][1].signal.aborted).toBe(false);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('bounds a stalled feed response body even when fetch has resolved', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', async () => ({ ok: true, json: () => new Promise(() => {}) }));
    const pending = expect(api.markets()).rejects.toThrow('15 секунд');
    await vi.advanceTimersByTimeAsync(15000);
    await pending;
  });

  it('turns invalid successful responses into retryable errors', async () => {
    vi.stubGlobal('fetch', async () => new Response('<html>unexpected</html>'));
    await expect(api.session()).rejects.toThrow('данные профиля');
    await expect(api.markets()).rejects.toThrow('список рынков');
  });

  it('preserves the server error when authorization fails', async () => {
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: 'Откройте в Telegram' }), { status: 401 }));
    await expect(api.session()).rejects.toMatchObject({ status: 401, message: 'Откройте в Telegram' });
  });
});
