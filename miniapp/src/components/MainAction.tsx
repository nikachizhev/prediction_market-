import { useEffect, useRef } from 'react';
import { look } from '../look';
import { isTelegram, tg } from '../telegram';

interface MainActionProps {
  text: string;
  onClick: () => void;
  disabled?: boolean;
  /** Render rapidly changing labels in the same React commit as their inputs. */
  inline?: boolean;
  /** Hex colour (Telegram's MainButton does not understand CSS variables). */
  color?: string;
  /** Shows progress and ignores taps. */
  busy?: boolean;
  /** Look of the browser fallback when no colour is given: blue or the ink colour. */
  variant?: 'primary' | 'ink';
}

/**
 * The screen's main action: Telegram's native MainButton inside Telegram,
 * a regular full-width button in a plain browser.
 */
// In the oracle hall Telegram's main button gets plain colours: the same as `--accent`.
const ACCENT = '#FF4A32';
const ACCENT_INK = '#12060A';

export function MainAction({ text, onClick, inline = false, disabled = false, color, busy = false, variant = 'primary' }: MainActionProps) {
  const inTelegram = !inline && isTelegram();
  const handler = useRef(onClick);
  handler.current = onClick;
  const blocked = useRef(disabled || busy);
  blocked.current = disabled || busy;

  useEffect(() => {
    if (!inTelegram) return;
    tg.MainButton.show();
    const off = tg.MainButton.onClick(() => {
      if (!blocked.current) handler.current();
    });
    return () => {
      off();
      tg.MainButton.hideProgress();
      tg.MainButton.hide();
    };
  }, [inTelegram]);

  useEffect(() => {
    if (!inTelegram) return;
    const theme = tg.themeParams;
    const hall = look === 'oracle';
    const fill = color ?? (hall ? ACCENT : theme.button_color);
    const ink = color ? '#FFFFFF' : hall ? ACCENT_INK : theme.button_text_color;
    // Telegram hideProgress may re-enable the button; apply validation afterwards.
    if (!busy) tg.MainButton.hideProgress();
    tg.MainButton.setParams({
      text,
      is_active: !disabled && !busy,
      ...(fill ? { color: fill } : {}),
      ...(ink ? { text_color: ink } : {}),
    });
    if (busy) tg.MainButton.showProgress();
  }, [inTelegram, text, disabled, color, busy]);

  if (inTelegram) return null;
  return (
    <button
      type="button"
      className={`button-primary button-block ${variant === 'ink' ? 'is-ink' : ''}`}
      style={color ? { background: color } : undefined}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      onClick={onClick}
    >
      {text}
    </button>
  );
}
