// Links to a market: «Поделиться» and the start_param deep link (docs/api.md, «Фаза 2»).
import { api, ApiError } from './api';
import { shareLink } from './market';
import { tg } from './telegram';

/**
 * Link that opens the market in the Mini App and keeps the referral:
 * `https://t.me/<bot>/<app>?startapp=ref_<code>` → `…?startapp=ref_<code>-m<id>`.
 * Without `startapp` in the referral link the market goes alone: `?startapp=m<id>`.
 */
export function marketShareLink(referralLink: string, marketId: number): string {
  return withMarket(referralLink, marketId, 'm');
}

/**
 * The brag card's link (T49): `…?startapp=ref_<code>-b<id>`. It opens the same market as `-m<id>`;
 * the server counts the opens. Without a referral code it is the plain `m<id>`.
 */
export function bragShareLink(referralLink: string, marketId: number): string {
  return withMarket(referralLink, marketId, 'b');
}

function withMarket(referralLink: string, marketId: number, mark: 'm' | 'b'): string {
  const m = /([?&]startapp=)([^&#]*)/.exec(referralLink);
  if (m) {
    const value = m[2] ? `${m[2]}-${mark}${marketId}` : `m${marketId}`;
    return referralLink.slice(0, m.index) + m[1] + value + referralLink.slice(m.index + m[0].length);
  }
  const sep = referralLink.includes('?') ? '&' : '?';
  return `${referralLink}${sep}startapp=m${marketId}`;
}

/** Market id from a start_param `m<id>`, `ref_<code>-m<id>` or a brag card's `ref_<code>-b<id>`; null for anything else. */
export function marketFromStartParam(startParam: string | null | undefined): number | null {
  // `ref_<code>-m<id>` (market share), `ref_<code>-b<id>` (brag card), `bc_<name>-m<id>` (broadcast button).
  const m = /^(?:ref_.+-[mb]|bc_[A-Za-z0-9-]+?-m|m)(\d+)$/.exec(startParam ?? '');
  if (!m) return null;
  const id = Number(m[1]);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

/** Chat code from a start_param `chat_<code>` (the chat's pinned link); null for anything else. */
export function chatFromStartParam(startParam: string | null | undefined): string | null {
  const m = /^chat_([A-Za-z0-9_-]{1,64})$/.exec(startParam ?? '');
  return m ? m[1] : null;
}

/** `wheel_demo` or `wheel_demo_<prize>`: the wheel's demo for trying the animation; null for anything else. */
export function wheelDemoFromStartParam(startParam: string | null | undefined): { prize: string | null } | null {
  const m = /^wheel_demo(?:_(\d{1,6}))?$/.exec(startParam ?? '');
  return m ? { prize: m[1] ?? null } : null;
}

/** Challenge code from a start_param `ch_<code>` (spec E11); null for anything else. */
export function challengeFromStartParam(startParam: string | null | undefined): string | null {
  const m = /^ch_([A-Za-z0-9_-]{1,64})$/.exec(startParam ?? '');
  return m ? m[1] : null;
}

/** Draft code from a start_param `draft_<code>` (the bot's «Изменить» under /market in a chat); null for anything else. */
export function draftFromStartParam(startParam: string | null | undefined): string | null {
  const m = /^draft_([A-Za-z0-9_-]{1,64})$/.exec(startParam ?? '');
  return m ? m[1] : null;
}

/**
 * «Поделиться»: a prepared message via Telegram.WebApp.shareMessage when the
 * client supports it; otherwise, or on any error, the regular t.me/share dialog.
 */
export async function shareMarket(market: { id: number; title: string }, referralLink: string): Promise<void> {
  tg.HapticFeedback.impact('light');
  api.event('share', { market: market.id }).catch(() => {});
  if (tg.canShareMessage) {
    try {
      const { prepared_message_id } = await api.shareMarket(market.id);
      await tg.shareMessage(prepared_message_id);
      return;
    } catch {
      // Fall through to the plain link.
    }
  }
  tg.openTelegramLink(shareLink(marketShareLink(referralLink, market.id), market.title));
}

/**
 * «Поделиться» of the brag card (T49): the prepared message when the client supports it; on a 503 or
 * any other failure — t.me/share with the server's text and the `-b<id>` link. A 400 (nothing to brag
 * about) is rethrown for the screen to show.
 */
export async function shareBrag(market: { id: number; title: string }, referralLink: string): Promise<void> {
  tg.HapticFeedback.impact('light');
  let text = '';
  try {
    const result = await api.brag(market.id);
    text = result.text;
    if (tg.canShareMessage) {
      try {
        await tg.shareMessage(result.prepared_message_id);
        return;
      } catch {
        // Fall through to the plain link.
      }
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 400) throw err;
    text = fallbackText(err);
  }
  tg.openTelegramLink(shareLink(bragShareLink(referralLink, market.id), text || market.title));
}

function fallbackText(err: unknown): string {
  const data = err instanceof ApiError ? err.data : null;
  if (data && typeof data === 'object' && 'text' in data && typeof data.text === 'string') return data.text;
  return '';
}
