import { Person } from "./Social";
// Someone else's profile (spec E12.3, E12.4; GET /api/traders/{id}): name with the frame of last
// week's top 3 and the earned badges only, without the time they were earned.
import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api, ApiError, type TraderProfile } from '../api';
import { Avatar } from '../components/Avatar';
import { BadgesCard } from '../components/Badges';
import { FrameCaption } from '../components/FrameCaption';
import { Skeleton } from '../components/Skeleton';
import { earnedBadges } from '../rewards';
import './profile.css';

type LoadState = 'loading' | 'ready' | 'missing' | 'error';

export function TraderScreen() {
  const { id = '' } = useParams();
  const traderId = Number(id);
  const [data, setData] = useState<TraderProfile | null>(null);
  const [state, setState] = useState<LoadState>('loading');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!Number.isInteger(traderId) || traderId <= 0) {
      setState('missing');
      return;
    }
    let cancelled = false;
    setState('loading');
    api
      .trader(traderId)
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setState('ready');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setState('missing');
          return;
        }
        setError(err instanceof ApiError ? err.message : 'Что-то пошло не так. Попробуйте ещё раз.');
        setState('error');
      });
    return () => {
      cancelled = true;
    };
  }, [traderId, attempt]);

  if (state === 'missing') {
    return (
      <div className="screen profile">
        <div className="feed-message sub">Профиль не найден.</div>
      </div>
    );
  }

  if (state === 'error') {
    return (
      <div className="screen profile">
        <div className="feed-message" role="alert">
          <p>Не удалось загрузить профиль. {error}</p>
          <button type="button" className="button-secondary" onClick={() => setAttempt((n) => n + 1)}>
            Повторить
          </button>
        </div>
      </div>
    );
  }

  if (state === 'loading' || !data) {
    return (
      <div className="screen profile" aria-busy="true">
        <header className="profile-head">
          <Skeleton width={64} height={64} radius={999} />
          <Skeleton width="50%" height={22} radius={6} />
        </header>
        <Skeleton height={160} radius={16} />
      </div>
    );
  }

  // An older server may send no badges at all: then there is no card.
  const badges = Array.isArray(data.badges) ? earnedBadges(data.badges) : null;
  return (
    <div className="screen profile">
      <header className="profile-head">
        <Avatar name={data.display_name} photo={data.photo_url} size={64} frame={data.frame} />
        <div className="profile-who">
          <h1 className="profile-name">{data.display_name}</h1>
          <FrameCaption frame={data.frame} />
        </div>
      </header>
      <Person key={data.id} id={data.id} />
      {badges && <BadgesCard badges={badges} mine={false} />}
    </div>
  );
}
