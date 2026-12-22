import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { request, type CalibrationBucket } from '../api';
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
type Network = { people: (User & { state: State })[] };
type ActiveMarket = { id: number; title: string; closes_at: string | null };
type ActiveBet = ActiveMarket & { market: number; side: 'yes' | 'no'; option: string | null };
type Profile = {
  state: State;
  calibration?: CalibrationBucket[];
  created: ActiveMarket[];
};
type Market = { queued: number | null; people: (User & { invited: boolean })[]; mine: Purchase[] };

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

const labels = { received: 'Входящие заявки', friends: 'Мои друзья', sent: 'Отправленные заявки' };

export function Friends() {
  const { me } = useSession();
  const { data, status } = useSocial<Network>('/social');
  const [id, setId] = useState('');
  if (!me) return null;
  const url = me.referral_link.replace(/startapp=.*/, 'startapp=friend_' + me.id);
  return <div className="screen social">
    <h1 className="screen-title">Друзья</h1>
    <section className="card social">
      <strong>Мой игровой ID · {me.id}</strong>
      <button className="button-primary is-ink" onClick={() => tg.openTelegramLink(shareLink(url, 'Добавь меня в друзья'))}>
        Отправить профиль в Telegram
      </button>
      <input aria-label="Игровой ID друга" placeholder="Введи игровой ID друга" inputMode="numeric"
        value={id} onChange={e => setId(e.target.value.replace(/\D/g, '').slice(0, 15))} />
      {Number(id) > 0 && Number(id) !== me.id && <Link to={`/trader/${Number(id)}`}>Открыть профиль №{id} →</Link>}
      <p className="sub small">Открой профиль и отправь заявку. Дружба начнётся после подтверждения.</p>
    </section>
    {status}
    {data && (['received', 'friends', 'sent'] as const).map(state => {
      const list = data.people.filter(p => p.state === state);
      return list.length > 0 && <section className="card social" key={state}>
        <strong>{labels[state]} · {list.length}</strong>
        {list.map(p => <Link key={p.id} to={`/trader/${p.id}`}>{p.name} · №{p.id} →</Link>)}
      </section>;
    })}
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
  const [bets, setBets] = useState(false);
  return <section className="card social">
    <div className="person-tabs" role="group" aria-label="Активность пользователя">
      <button type="button" aria-pressed={!bets} onClick={() => setBets(false)}>Активные рынки</button>
      <button type="button" aria-pressed={bets} onClick={() => setBets(true)}>Активные ставки</button>
    </div>
    {!bets && !data.created.length && <p className="sub">У автора пока нет активных публичных рынков.</p>}
    {!bets && data.created.map(m => (
      <Link key={m.id} className="social-row" to={`/market/${m.id}`}>
        <strong>{m.title}</strong>
        <span className="small sub">{m.closes_at ? formatEnds(m.closes_at) : 'Приём открыт'}</span>
      </Link>
    ))}
    {bets && (data.state === 'friends'
      ? <ActiveBets id={id} />
      : <p className="sub">Открытые ставки видны после подтверждения дружбы.</p>)}
  </section>;
}

export function Person({ id }: { id: number }) {
  const { data, status, send, busy } = useSocial<Profile>(`/social/people/${id}`);
  return <>
    <section className="card social">{status}
    {data && <>
      <span className="small sub">Игровой ID · {id}</span>
      {data.state === 'friends' && <strong>Вы друзья</strong>}
      {data.state === 'sent' && <span>Заявка отправлена</span>}
      {(data.state === 'none' || data.state === 'received') &&
        <button disabled={busy} className="button-primary is-ink"
          onClick={() => send({ action: data.state === 'none' ? 'request' : 'accept' })}>
          {data.state === 'none' ? 'Добавить в друзья' : 'Принять заявку'}
        </button>}
      {data.state !== 'none' && <button disabled={busy} className="button-secondary" onClick={() => {
        if (data.state !== 'friends' || window.confirm('Удалить из друзей?')) send({ action: 'remove' });
      }}>{data.state === 'friends' ? 'Удалить из друзей' : data.state === 'sent' ? 'Отозвать заявку' : 'Отклонить'}</button>}

    </>}
    </section>
    {data?.calibration && (data.calibration.length
      ? <Calibration key={id} buckets={data.calibration} publicProfile />
      : <section className="card social">
          <h2 className="profile-section-title">Точность прогнозов</h2>
          <p className="small sub">Пока нет публичных прогнозов с итогом, доступных для статистики.</p>
        </section>)}
    {data && <ProfileMarkets id={id} data={data} />}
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
        <button className="button-secondary" disabled={busy || !data.people.length}
          onClick={() => setConfirm(!confirm)}>Разослать друзьям</button>
        <button className="button-secondary" aria-expanded={show} onClick={() => setShow(!show)}>
          {show ? 'Скрыть ставки' : 'Посмотреть ставки друзей'}
        </button>
      </div>
      {confirm && <div className="social">
        <span>Отправить рынок всем друзьям через бота? Получателей — {data.people.length}. Повторно сообщение не придёт.</span>
        <button className="button-primary is-ink" disabled={busy} onClick={() => {
          setConfirm(false);
          void send({ broadcast: true });
        }}>Отправить всем</button>
        <button className="button-secondary" onClick={() => setConfirm(false)}>Отмена</button>
      </div>}
      {data.queued !== null && <span role="status" className="sub small">Новых сообщений в очереди бота — {data.queued}</span>}
      {!data.people.length && <Link to="/friends">Добавить друзей →</Link>}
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
