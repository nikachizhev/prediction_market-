import { useState } from 'react';
import type { Frame } from '../api';
import { initials } from '../rating';
import { frameOf } from '../rewards';
import './avatar.css';

interface AvatarProps {
  name: string;
  photo: string | null;
  size?: number;
  /** Text instead of initials, e.g. «Ты». */
  label?: string;
  /** Ring of last week's top 3 (spec E12.3); null or missing — no ring. */
  frame?: Frame | null;
  className?: string;
}

/** Round avatar: Telegram photo, or initials when there is none (or it fails to load). */
export function Avatar({ name, photo, size = 36, label, frame, className }: AvatarProps) {
  const [broken, setBroken] = useState(false);
  const style = { width: size, height: size };
  const ring = frameOf(frame);
  const classes = ['avatar', ring ? `has-frame is-${ring}` : '', className ?? ''].filter(Boolean).join(' ');
  if (photo && !broken) {
    return <img className={classes} src={photo} alt="" style={style} onError={() => setBroken(true)} />;
  }
  return (
    <span className={classes} style={{ ...style, fontSize: Math.round(size * 0.36) }} aria-hidden="true">
      {label ?? initials(name)}
    </span>
  );
}
