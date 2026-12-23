import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { request, type TraderProfile, type CalibrationBucket } from '../api';
import { BottomSheet } from '../components/BottomSheet';
import { Avatar } from '../components/Avatar';
import { FrameCaption } from '../components/FrameCaption';
import { Calibration } from '../components/Calibration';
import { formatEnds } from '../format';
import { shareLink } from '../market';
import { useSession } from '../session';
import { tg } from '../telegram';
import './social.css';

type User = { id: number; name: string };
type State = 'none' | 'sent' | 'received' | 'friends';
type Purchase = {
  id: number; author: User; market: number; title: string;
  side: 'yes' | 'no'; amount: string; at: string; shared: boolean; counted: boolean;
};
type Stream = { activity: Purchase[] };
type Network = {
  people: (User & { state: State; photo_url: string | null })[];
  blocked?: User[];
  friend_count?: number;
  has_new_requests?: boolean;
  unread_requests?: number[];
};
type ActiveMarket = { id: number; title: string; closes_at: string | null };
type ActiveBet = ActiveMarket & { market: number; side: 'yes' | 'no'; option: string | null };
const permissions = {
  allow_invites: 'Приглашать меня на рынки',
  allow_bets: 'Видеть мои ставки и статистику',
  allow_markets: 'Видеть рынки в моём профиле',
  allow_avatar: 'Видеть мою аватарку',
} as const;
type Permission = keyof typeof permissions;
type Profile = {
  blocked: boolean;
  restricted: boolean;
  permissions?: Record<Permission, boolean>;
  bets_visible: boolean;
  markets_visible: boolean;
  state: State;
  subscribed: boolean;
  calibration?: CalibrationBucket[];
  created: ActiveMarket[];
};
type Market = { recipients: number; delivered: number; has_friends: boolean; queued: number | null; people: (User & { invited: boolean })[]; mine: Purchase[] };

function useSocial<T>(path: string, revision?: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let live = true;
    setError('');
    setBusy(true);
    request<T>('GET', path).then(d => { if (live) setData(d); })
      .catch(e => { if (live) setError(e.message); })
      .finally(() => { if (live) setBusy(false); });
    return () => { live = false; };
  }, [path, revision, retry]);
  async function send(body: object) {
    if (busy) return;
    setBusy(true);
    setError('');
    try { setData(await request<T>('POST', path, body)); }
    catch (e) { setError(e instanceof Error ? e.message : 'Ошибка соединения'); }
    finally { setBusy(false); }
  }
  const status = error ? <p role="alert">{error} <button onClick={() => setRetry(n => n + 1)}>Обновить</button></p>
    : !data && <span className="sub">Загрузка…</span>;
  return { data, send, busy, status };
}

export function FriendLink() {
  return <Link className="social-link" to="/friends">Друзья и заявки <span>→</span></Link>;
}

function summary(p: Purchase) {
  return (p.side === 'yes' ? 'ДА' : 'НЕТ') + ' · ' + Number(p.amount) + ' монет · ' +
    new Date(p.at).toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function Activity({ rows }: { rows: Purchase[] }) {
  return <>{rows.length === 0 && <p className="sub">Нет ставок, открытых по имени.</p>}
    {rows.map(p => <div className="social-row" key={p.id}>
      <Link to={`/trader/${p.author.id}`}><strong>{p.author.name}</strong></Link>
      <span>{p.title}</span>
      <span className="sub small">{summary(p)}</span>
    </div>)}</>;
}

export function Friends({ section = 'preview' }: { section?: 'preview' | 'friends' | 'requests' }) {
  const full = section !== 'preview';
  const requests = section === 'requests';
  const title = requests ? 'Заявки' : 'Друзья';
  const { me } = useSession();
  const [version, setVersion] = useState(0);
  const { data, status, busy } = useSocial<Network>(full ? `/social?list=${section}` : '/social?preview=1', String(version));
  const [id, setId] = useState('');
  const [query, setQuery] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const ids = data?.unread_requests;
    if (!requests || !ids?.length) return;
    let live = true;
    request('POST', '/social/requests/seen', { ids }).catch(() => {
      if (live) setError('Не удалось отметить заявки как просмотренные.');
    });
    return () => { live = false; };
  }, [requests, data]);

  async function respond(person: number, action: 'accept' | 'decline') {
    setSaving(true);
    setError('');
    try {
      await request('POST', `/social/people/${person}`, { action });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не удалось обновить заявку');
    } finally {
      setSaving(false);
      setVersion(n => n + 1);
    }
  }

  if (!me) return null;
  const needle = full ? query.trim().toLocaleLowerCase('ru') : '';
  const people = (data?.people ?? []).filter(p => p.name.toLocaleLowerCase('ru').includes(needle));
  const rows = requests
    ? [...people.filter(p => p.state === 'received'), ...people.filter(p => p.state === 'sent')]
    : people.filter(p => p.state === 'friends');
  const url = me.referral_link.replace(/startapp=.*/, 'startapp=friend_' + me.id);
  return <div className="screen social">
    <h1 className="screen-title">{full ? title : 'Друзья и заявки'}</h1>
    {full ? <input type="search" aria-label="Поиск по имени" placeholder="Поиск по имени"
      value={query} onChange={e => setQuery(e.target.value)} /> : <section className="card social">
      <strong>Мой игровой ID · {me.id}</strong>
      <button className="button-primary is-ink" onClick={() => tg.openTelegramLink(shareLink(url, 'Добавь меня в друзья'))}>
        Отправить профиль в Telegram
      </button>
      <input aria-label="Игровой ID друга" placeholder="Введи игровой ID друга" inputMode="numeric"
        value={id} onChange={e => setId(e.target.value.replace(/\D/g, '').slice(0, 15))} />
      {Number(id) > 0 && Number(id) !== me.id && <Link to={`/trader/${Number(id)}`}>Открыть профиль №{id} →</Link>}
      <p className="sub small">Открой профиль и отправь заявку. Дружба начнётся после подтверждения.</p>
    </section>}
    {status}
    {error && <p role="alert">{error}</p>}
    {!full && <Link className="card request-link" to="/friends/requests">
      Заявки
      {data?.has_new_requests && <span className="request-dot" role="img" aria-label="Новые заявки" />}
      <span aria-hidden="true">→</span>
    </Link>}
    {data && !rows.length && <p className="sub">{needle ? 'Никого не нашли' : requests ? 'Пока нет заявок' : 'Пока нет друзей'}</p>}
    {rows.length > 0 && (
      <section className="card social">
        {!full && <Link className="social-link" to="/friends/all">Друзья · {data?.friend_count ?? rows.length}<span>Все →</span></Link>}
        {(full ? rows : rows.slice(0, 3)).map(p => (
          <div className="social-row" key={p.id}>
            <Link className="contact-link" to={`/trader/${p.id}`}>
              <Avatar name={p.name} photo={p.photo_url} size={40} />
              <span><strong>{p.name}</strong><span className="sub small">№{p.id}</span></span>
              <span aria-hidden="true">→</span>
            </Link>
            {p.state === 'sent' && <span className="sub small">Заявка отправлена</span>}
            {p.state === 'received' && <div className="social-actions">
              <button className="button-primary is-ink" disabled={saving || busy}
                onClick={() => respond(p.id, 'accept')}>Принять</button>
              <button className="button-secondary" disabled={saving || busy}
                onClick={() => respond(p.id, 'decline')}>Отклонить</button>
            </div>}
          </div>
        ))}
      </section>
    )}
    {!full && !!data?.blocked?.length && <details className="card social">
      <summary>Заблокированные · {data.blocked.length}</summary>
      {data.blocked.map(p =>
        <Link className="social-link" key={p.id} to={`/trader/${p.id}`}>{p.name} · №{p.id} →</Link>)}
    </details>}
  </div>;
}

function ActiveBets({ id }: { id: number }) {
  const { data, status } = useSocial<{ items: ActiveBet[] }>(`/social/people/${id}/bets`);
  if (!data) return <>{status}</>;
  if (!data.items.length) return <p className="sub">Нет активных ставок, открытых для друзей.</p>;
  return <>{data.items.map(bet => (
    <Link className="social-row" key={bet.id} to={`/market/${bet.market}`}>
      <strong>{bet.title}</strong>
      {bet.option && <span>{bet.option}</span>}
      <span className="small sub">
        <b className={`profile-pick is-${bet.side}`}>{bet.side === 'yes' ? 'ДА' : 'НЕТ'}</b>
        {bet.closes_at && ' · ' + formatEnds(bet.closes_at)}
      </span>
    </Link>
  ))}</>;
}

function ProfileMarkets({ id, data }: { id: number; data: Profile }) {
  const [showBets, setBets] = useState(false);
  const canBet = data.state === 'friends' && data.bets_visible !== false;
  const canMarket = data.markets_visible !== false;
  if (!canBet && !canMarket) return null;
  const bets = canBet && (showBets || !canMarket);
  return <section className="card social">
    {!canBet || !canMarket ? <strong>{bets ? 'Активные ставки' : 'Активные рынки'}</strong> : <div className="person-tabs" role="group" aria-label="Активность пользователя">
      <button type="button" aria-pressed={!bets} onClick={() => setBets(false)}>Активные рынки</button>
      <button type="button" aria-pressed={bets} onClick={() => setBets(true)}>Активные ставки</button>
    </div>}
    {!bets && !data.created.length && <p className="sub">У автора пока нет активных публичных рынков.</p>}
    {!bets && data.created.map(m => (
      <Link key={m.id} className="social-row" to={`/market/${m.id}`}>
        <strong>{m.title}</strong>
        <span className="small sub">{m.closes_at ? formatEnds(m.closes_at) : 'Приём открыт'}</span>
      </Link>
    ))}
    {bets && <ActiveBets id={id} />}
  </section>;
}

export function Person({ trader, children }: { trader: TraderProfile; children: ReactNode }) {
  const id = trader.id;
  const [menu, setMenu] = useState(false);
  const { data, status, send, busy } = useSocial<Profile>(`/social/people/${id}`);
  const label = data?.subscribed ? 'Отключить уведомления о рынках' : 'Уведомлять о новых рынках';
  return <>
    <header className="profile-head">
      <Avatar name={trader.display_name} photo={trader.photo_url} size={64} frame={trader.frame} />
      <div className="profile-who">
        <h1 className="profile-name">{trader.display_name}</h1>
        <FrameCaption frame={trader.frame} />
      </div>
      <div className="person-actions">
        {data && !data.restricted && <button type="button" className="author-bell" title={label} aria-label={label}
          aria-pressed={data.subscribed} disabled={busy}
          onClick={() => send({ action: data.subscribed ? 'unsubscribe' : 'subscribe' })}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill={data.subscribed ? 'currentColor' : 'none'}
            stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0" />
          </svg>
        </button>}
        {data && <button type="button" className="author-bell" aria-label="Настройки доступа"
          aria-haspopup="dialog" aria-expanded={menu} onClick={() => setMenu(true)}>
          <svg width="20" height="22" viewBox="0 0 20 22" fill="currentColor" aria-hidden="true">
            <circle cx="10" cy="4" r="2" /><circle cx="10" cy="11" r="2" /><circle cx="10" cy="18" r="2" />
          </svg>
        </button>}
      </div>
    </header>
    {data && <BottomSheet open={menu} onClose={() => setMenu(false)} label="Настройки доступа">
      <div className="social access-sheet">
        <h2 className="profile-section-title">{trader.display_name}</h2>
        {data.state === 'friends' && data.permissions && <>
          <span className="sub small">Разрешить этому другу</span>
          {(Object.keys(permissions) as Permission[]).map(name => (
            <button type="button" className="access-toggle" role="switch" key={name}
              disabled={busy} aria-checked={data.permissions![name]}
              onClick={() => send({ action: 'permission', name, allow: !data.permissions![name] })}>
              {permissions[name]}<span aria-hidden="true" />
            </button>
          ))}
          <p className="sub small">Скрытые в профиле рынки остаются в общей ленте. Уведомления об их публикации другу не придут.</p>
        </>}
        {status}
        {data.state === 'friends' && <button className="remove-friend" disabled={busy} onClick={() => {
          if (!window.confirm('Удалить из друзей?')) return;
          setMenu(false);
          void send({ action: 'remove' });
        }}>Удалить из друзей</button>}
        <button className="button-secondary" disabled={busy} onClick={() => {
          if (!data.blocked && !window.confirm('Заблокировать пользователя? Дружба, заявки и взаимные подписки будут удалены.')) return;
          setMenu(false);
          void send({ action: data.blocked ? 'unblock' : 'block' });
        }}>{data.blocked ? 'Разблокировать' : 'Заблокировать'}</button>
        <button className="button-secondary" onClick={() => setMenu(false)}>Закрыть</button>
      </div>
    </BottomSheet>}
    <section className="card social">{status}
    {data?.restricted && <span className="sub">{data.blocked ? 'Вы заблокировали пользователя' : 'Взаимодействие недоступно'}</span>}
    {data && !data.restricted && <>
      <span className="small sub">Игровой ID · {id}</span>
      {data.state !== 'friends' && <span className="small sub">Ставки и статистика доступны только друзьям.</span>}
      {data.state === 'friends' && <strong>Вы друзья</strong>}
      {data.state === 'sent' && <span>Заявка отправлена</span>}
      {(data.state === 'none' || data.state === 'received') &&
        <button disabled={busy} className="button-primary is-ink"
          onClick={() => send({ action: data.state === 'none' ? 'request' : 'accept' })}>
          {data.state === 'none' ? 'Добавить в друзья' : 'Принять заявку'}
        </button>}
      {(data.state === 'received' || data.state === 'sent') &&
        <button disabled={busy} className="button-secondary"
          onClick={() => send({ action: data.state === 'received' ? 'decline' : 'remove' })}>
          {data.state === 'sent' ? 'Отозвать заявку' : 'Отклонить'}
        </button>}
    </>}
    </section>
    {children}
    {data?.state === 'friends' && data.calibration && (data.calibration.length
      ? <Calibration key={id} buckets={data.calibration} publicProfile />
      : <section className="card social">
          <h2 className="profile-section-title">Точность прогнозов</h2>
          <p className="small sub">Пока нет публичных прогнозов с итогом, доступных для статистики.</p>
        </section>)}
    {data && !data.restricted && <ProfileMarkets id={id} data={data} />}
  </>;
}

function Votes({ id }: { id: number }) {
  const { data, status } = useSocial<Stream & {
    stats: { title: string; count: number; yes: number }[];
  }>(`/social/markets/${id}/votes`);
  return <div className="social">{status}
    {data && <>
      {data.stats.map((s, i) => <div className="social-row" key={i}>
        <strong>{s.title}</strong>
        <span>ДА {s.yes}% · НЕТ {100 - s.yes}%</span>
        <div className="social-bar"><div style={{ width: s.yes + '%' }} /></div>
        <span className="sub small">Участвуют {s.count} · один голос от каждого друга</span>
      </div>)}
      <span className="sub small">Проценты появляются от трёх друзей по каждому вопросу. Учитывается последняя ставка без отметки об исключении.</span>
      <strong>Открытые ставки</strong>
      <Activity rows={data.activity} />
    </>}
  </div>;
}

export function MarketFriends({ id, spent }: { id: number; spent?: string }) {
  const { data, status, busy, send } = useSocial<Market>(`/social/markets/${id}`, spent);
  const [show, setShow] = useState(false);
  const [confirm, setConfirm] = useState(false);
  return <section className="social social-market card">
    {status}
    {data && <>
      <div className="social-actions">
        <button className="button-secondary" disabled={busy || !data.has_friends}
          onClick={() => setConfirm(!confirm)}>Разослать друзьям</button>
        <button className="button-secondary" aria-expanded={show} onClick={() => setShow(!show)}>
          {show ? 'Скрыть ставки' : 'Посмотреть ставки друзей'}
        </button>
      </div>
      {confirm && <div className="social">
        <span>{data.recipients
          ? `Отправить друзьям, которые включили ваш колокольчик? Получателей — ${data.recipients}.`
          : 'Сейчас нет новых получателей. Рассылка доступна друзьям, которые включили ваш колокольчик.'}</span>
        <span className="small sub">Один рынок отправляется один раз. До трёх рекомендаций и личных приглашений одному другу за 24 часа.</span>
        {data.recipients > 0 && <button className="button-primary is-ink" disabled={busy} onClick={() => {
          setConfirm(false);
          void send({ broadcast: true });
        }}>Отправить</button>}
        <button className="button-secondary" onClick={() => setConfirm(false)}>Отмена</button>
      </div>}
      {data.queued !== null && <span role="status" className="sub small">Рекомендаций в приложении — {data.delivered}. В очереди бота — {data.queued}</span>}
      {!data.has_friends && <Link to="/friends">Добавить друзей →</Link>}
      {show && <Votes id={id} />}
      {!!data.people.length && <details>
        <summary>Пригласить лично</summary>
        {data.people.map(p => <button className="button-secondary button-block" key={p.id} disabled={busy || p.invited}
          onClick={() => send({ invite: p.id })}>{p.name} · {p.invited ? 'Отправлено' : 'Пригласить'}</button>)}
      </details>}
      {!!data.mine.length && <details>
        <summary>Мои ставки · доступ по имени</summary>
        <p className="sub small">Все нынешние и будущие друзья увидят имя, сторону, сумму и время открытой покупки, даже после продажи. Публикация не меняет участие в процентах.</p>
        {data.mine.map(p => <div key={p.id} className="social-row">
          <span>{p.title} · {summary(p)}</span>
          <span className="small sub">{p.counted ? 'Участвует в статистике' : 'Вне статистики'}</span>
          <button className="button-secondary" disabled={busy} onClick={() => send({ trade: p.id, share: !p.shared })}>
            {p.shared ? 'Скрыть от друзей' : 'Показать друзьям по имени'}
          </button>
        </div>)}
      </details>}
    </>}
  </section>;
}
