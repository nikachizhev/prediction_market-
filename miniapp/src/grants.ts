// Text of the toasts about coins granted on app open and for the first forecast of the day.
import type { Grant } from './api';
import { formatMoney, plural } from './format';

const LABELS: Partial<Record<Grant['kind'], string>> = {
  daily: 'Бонус дня',
  insurance: 'Страховка',
  forecast: 'Бонус за прогноз',
};

const coins = (amount: number) => `+${formatMoney(amount)} ${plural(Math.floor(amount), 'монета', 'монеты', 'монет')}`;

/**
 * "Бонус дня: +20 монет" (docs/mockups/Main.dc.html); the daily bonus has no run since T56.
 * The forecast bonus (phase 3f, spec E12.1): "Бонус за прогноз: +10 монет · 2 дня подряд, завтра +15";
 * on the first day only "завтра +10". The starter pack is left out: onboarding shows it.
 * Returns null when there is nothing to say.
 */
export function grantMessage(granted: Grant[]): string | null {
  const parts = granted
    .filter((g) => LABELS[g.kind])
    .map((g) => {
      const text = `${LABELS[g.kind]}: ${coins(Number(g.amount))}`;
      return g.kind === 'forecast' ? `${text}${streakSuffix(g)}` : text;
    });
  return parts.length ? parts.join(' · ') : null;
}

/** The toast after a purchase: the acceptance, then the forecast bonus when the purchase earned one. */
export function tradeMessage(accepted: string, granted: Grant | undefined): string {
  const bonus = granted ? grantMessage([granted]) : null;
  return bonus ? `${accepted}. ${bonus}` : accepted;
}

function streakSuffix(grant: Grant): string {
  if (grant.tomorrow === undefined || grant.streak === undefined) return '';
  const tomorrow = `завтра +${formatMoney(grant.tomorrow)}`;
  if (grant.streak < 2) return ` · ${tomorrow}`;
  return ` · ${grant.streak} ${plural(grant.streak, 'день', 'дня', 'дней')} подряд, ${tomorrow}`;
}
