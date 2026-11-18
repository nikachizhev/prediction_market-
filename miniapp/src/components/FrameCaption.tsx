// «1 место прошлой недели» under a framed name (spec E12.3). Goes with <Avatar frame={…} />;
// also meant for the market author's line in Market.tsx.
import type { Frame } from '../api';
import { frameLabel, frameOf } from '../rewards';
import './avatar.css';
import './rewards.css';

/** Nothing without a frame. */
export function FrameCaption({ frame }: { frame: Frame | null | undefined }) {
  const ring = frameOf(frame);
  const label = frameLabel(ring);
  if (!ring || !label) return null;
  return <span className={`frame-caption is-${ring}`}>{label}</span>;
}
