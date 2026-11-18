// «Карточка-хвастовство» (T49): the `-b<id>` link, the brag request and its fallbacks.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './api';
import { bragShareLink, marketFromStartParam, marketShareLink, shareBrag } from './links';

const REF = 'https://t.me/bot/app?startapp=ref_A';
const TEXT = 'Угадал с шансом 12%, +340 монет\nОтменят ли зачёт по физике?';

function shareUrl(link: string, text: string): string {
  return `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`;
}

function telegram(withShareMessage: boolean) {
  const shareMessage = vi.fn((_id: string, cb: (sent: boolean) => void) => cb(true));
  const openTelegramLink = vi.fn();
  const webApp = {
    initData: 'x',
    isVersionAtLeast: () => withShareMessage,
    ...(withShareMessage ? { shareMessage } : {}),
    openTelegramLink,
    HapticFeedback: { impactOccurred: vi.fn() },
  };
  vi.stubGlobal('window', { Telegram: { WebApp: webApp } });
  return { shareMessage, openTelegramLink };
}

describe('bragShareLink', () => {
  it('appends -b<id> to the referral start_param', () => {
    expect(bragShareLink('https://t.me/bot/app?startapp=ref_7Q2K', 12)).toBe('https://t.me/bot/app?startapp=ref_7Q2K-b12');
  });

  it('is the plain market link without a referral code', () => {
    expect(bragShareLink('https://t.me/bot/app?startapp=', 3)).toBe('https://t.me/bot/app?startapp=m3');
    expect(bragShareLink('https://t.me/bot/app', 3)).toBe('https://t.me/bot/app?startapp=m3');
  });

  it('leaves the market link as it was', () => {
    expect(marketShareLink('https://t.me/bot/app?startapp=ref_7Q2K', 12)).toBe('https://t.me/bot/app?startapp=ref_7Q2K-m12');
  });
});

describe('marketFromStartParam with a brag link', () => {
  it('opens the same market as -m<id>', () => {
    expect(marketFromStartParam('ref_7Q2K-b42')).toBe(42);
    expect(marketFromStartParam('ref_7Q2K-m42')).toBe(42);
  });

  it('ignores broken or bare brag params', () => {
    expect(marketFromStartParam('b42')).toBeNull();
    expect(marketFromStartParam('ref_7Q2K-b0')).toBeNull();
    expect(marketFromStartParam('ref_7Q2K-bx')).toBeNull();
    expect(marketFromStartParam('ref_7Q2K-x42')).toBeNull();
  });
});

describe('shareBrag', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('sends the prepared message when Telegram supports it', async () => {
    const { shareMessage, openTelegramLink } = telegram(true);
    vi.spyOn(api, 'brag').mockResolvedValue({ prepared_message_id: 'pm1', text: TEXT });
    await shareBrag({ id: 9, title: 'Q' }, REF);
    expect(shareMessage.mock.calls[0][0]).toBe('pm1');
    expect(openTelegramLink).not.toHaveBeenCalled();
  });

  it('opens t.me/share with the text when shareMessage is missing', async () => {
    const { openTelegramLink } = telegram(false);
    vi.spyOn(api, 'brag').mockResolvedValue({ prepared_message_id: 'pm1', text: TEXT });
    await shareBrag({ id: 9, title: 'Q' }, REF);
    expect(openTelegramLink.mock.calls[0][0]).toBe(shareUrl('https://t.me/bot/app?startapp=ref_A-b9', TEXT));
  });

  it('falls back to t.me/share with the text of a 503', async () => {
    const { shareMessage, openTelegramLink } = telegram(true);
    vi.spyOn(api, 'brag').mockRejectedValue(new ApiError(503, 'Telegram сейчас недоступен.', { error: 'x', text: TEXT }));
    await shareBrag({ id: 9, title: 'Q' }, REF);
    expect(shareMessage).not.toHaveBeenCalled();
    expect(openTelegramLink.mock.calls[0][0]).toBe(shareUrl('https://t.me/bot/app?startapp=ref_A-b9', TEXT));
  });

  it('uses the title when there is no text at all', async () => {
    const { openTelegramLink } = telegram(true);
    vi.spyOn(api, 'brag').mockRejectedValue(new ApiError(0, 'Нет соединения.'));
    await shareBrag({ id: 9, title: 'Q' }, REF);
    expect(openTelegramLink.mock.calls[0][0]).toBe(shareUrl('https://t.me/bot/app?startapp=ref_A-b9', 'Q'));
  });

  it('rethrows a 400: nothing to brag about', async () => {
    const { openTelegramLink } = telegram(true);
    vi.spyOn(api, 'brag').mockRejectedValue(new ApiError(400, 'Нельзя.'));
    await expect(shareBrag({ id: 9, title: 'Q' }, REF)).rejects.toMatchObject({ status: 400 });
    expect(openTelegramLink).not.toHaveBeenCalled();
  });
});

describe('api.brag', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('posts to /markets/{id}/brag and keeps the 503 body', async () => {
    const fetch = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify({ error: 'Telegram сейчас недоступен.', text: TEXT }), { status: 503 }),
    );
    vi.stubGlobal('fetch', fetch);
    const err = await api.brag(5).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(503);
    expect((err as ApiError).data).toEqual({ error: 'Telegram сейчас недоступен.', text: TEXT });
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(`${init.method} ${url}`).toBe('POST /api/markets/5/brag');
  });
});

describe('marketFromStartParam with a broadcast link', () => {
  it('opens the market of `bc_<name>-m<id>` and nothing for `bc_<name>`', () => {
    expect(marketFromStartParam('bc_back-nov-m17')).toBe(17);
    expect(marketFromStartParam('bc_back-nov')).toBeNull();
    expect(marketFromStartParam('bc_-m17')).toBeNull();
  });
});
