import { useEffect, useRef } from 'react';

/** Count a card once, after at least half of it enters the viewport. */
export function useImpression<T>(item: T, onImpression?: (item: T) => void) {
  const article = useRef<HTMLElement>(null);
  const seen = useRef(false);
  useEffect(() => {
    if (!article.current || !onImpression || seen.current || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver((entries) => {
      if (!seen.current && entries.some((entry) => entry.isIntersecting && entry.intersectionRatio >= 0.5)) {
        seen.current = true;
        onImpression(item);
        observer.disconnect();
      }
    }, { threshold: 0.5 });
    observer.observe(article.current);
    return () => observer.disconnect();
  }, [item, onImpression]);
  return article;
}
