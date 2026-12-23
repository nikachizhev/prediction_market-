import { isWebsitePath } from './website';
import { Friends } from "./screens/Social";
import { useEffect, useRef, type ReactNode } from 'react';
import { createBrowserRouter, Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { Backdrop } from './components/Backdrop';
import { look } from './look';
import { BalancePill } from './components/BalancePill';
import { TabBar } from './components/TabBar';
import { useToast } from './components/Toast';
import { grantMessage } from './grants';
import { challengeFromStartParam, chatFromStartParam, draftFromStartParam, marketFromStartParam } from './links';
import { Onboarding } from './screens/Onboarding';
import { NewsScreen } from './screens/News';
import { Placeholder } from './screens/Placeholder';
import { useSession } from './session';
import { tg } from './telegram';
import {
  ChallengeScreen,
  CreateScreen,
  CreatedScreen,
  NewChallengeScreen,
  FeedScreen,
  MarketScreen,
  MineScreen,
  NotFoundScreen,
  NotificationsScreen,
  ProfileScreen,
  RatingScreen,
  ChatScreen,
  TraderScreen,
  GiveawayScreen,
} from './screens/screens';

const TAB_PATHS = new Set(['/', '/mine', '/create', '/rating', '/profile']);
const website = isWebsitePath(window.location.pathname);

function WebsiteHeader() {
  return (
    <header className="web-header">
      <div className="web-header-inner">
        <Link to="/" className="web-brand">Рынок прогнозов</Link>
        <nav className="web-nav" aria-label="Разделы сайта">
          <NavLink to="/" end>Рынки</NavLink>
          <NavLink to="/mine">Мои прогнозы</NavLink>
          <NavLink to="/rating">Рейтинг</NavLink>
          <NavLink to="/profile">Профиль</NavLink>
        </nav>
        <Link to="/create" className="web-create">＋ Создать рынок</Link>
      </div>
    </header>
  );
}

/** Shows Telegram's system back button on nested screens; the tab bar on top-level ones. */
function Layout() {
  const location = useLocation();
  const navigate = useNavigate();
  const nested = !TAB_PATHS.has(location.pathname);
  const { me, newAccount } = useSession();
  const onboarding = !!me && newAccount && !me.onboarded;
  useGrantToast();
  useMarketDeepLink(!!me && !onboarding);

  useEffect(() => {
    if (!nested) {
      tg.BackButton.hide();
      return;
    }
    tg.BackButton.show();
    const off = tg.BackButton.onClick(() => {
      // Opened directly by a deep link: there is no history to go back to.
      if (window.history.state && window.history.state.idx > 0) navigate(-1);
      else navigate('/', { replace: true });
    });
    return off;
  }, [nested, navigate]);

  if (onboarding) {
    return (
      <div className="app">
        {look === 'oracle' && <Backdrop />}
        <Onboarding />
      </div>
    );
  }

  return (
    <div className={website ? 'app website' : 'app'}>
      {look === 'oracle' && <Backdrop />}
      {website && <WebsiteHeader />}
      <SessionGate>
        <main className="app-main">
          <Outlet />
        </main>
      </SessionGate>
      {!website && !nested && <TabBar />}
    </div>
  );
}

// The start_param is the same for the whole launch: open its market only once.
let deepLinkHandled = false;

/**
 * `startapp=ref_<code>-m<id>` or `m<id>` opens the market, `chat_<code>` the closed chat,
 * `ch_<code>` the challenge, `draft_<code>` the creation preview of a chat draft, once the session is ready.
 */
function useMarketDeepLink(ready: boolean) {
  const navigate = useNavigate();
  useEffect(() => {
    if (!ready || deepLinkHandled) return;
    deepLinkHandled = true;
    const friend = /^friend_([1-9][0-9]*)$/.exec(tg.startParam || "");
    if (friend) { navigate(`/trader/${friend[1]}`); return; }
    const id = marketFromStartParam(tg.startParam);
    if (id !== null) {
      navigate(`/market/${id}`);
      return;
    }
    const chat = chatFromStartParam(tg.startParam);
    if (chat !== null) {
      navigate(`/chat/${encodeURIComponent(chat)}`);
      return;
    }
    const challenge = challengeFromStartParam(tg.startParam);
    if (challenge !== null) {
      navigate(`/challenge/${encodeURIComponent(challenge)}`);
      return;
    }
    const draft = draftFromStartParam(tg.startParam);
    if (draft !== null) navigate(`/create?draft=${encodeURIComponent(draft)}`);
  }, [ready, navigate]);
}

/** Tells once per launch about the daily bonus or insurance granted by POST /api/session. */
function useGrantToast() {
  const { granted } = useSession();
  const toast = useToast();
  const shown = useRef(false);
  useEffect(() => {
    if (shown.current) return;
    const text = grantMessage(granted);
    if (!text) return;
    shown.current = true;
    tg.HapticFeedback.notification('success');
    toast(text);
  }, [granted, toast]);
}

/** Shows an error with a retry button if the session could not start. */
function SessionGate({ children }: { children: ReactNode }) {
  const { me, error, retry } = useSession();
  if (error) {
    return (
      <div className="screen session-error" role="alert">
        <h1 className="screen-title">Не удалось войти</h1>
        <p className="sub">{error.message}</p>
        <button type="button" className="button-primary" onClick={retry}>
          Повторить
        </button>
      </div>
    );
  }
  // Screens call the API only after POST /api/session: it is the request that
  // creates the account and decides about the starter pack and the daily bonus.
  if (!me) return <Placeholder title="Входим в «Чутьё»…" header={<BalancePill />} cards={3} />;
  return <>{children}</>;
}

export const router = createBrowserRouter(
  [
    {
      element: <Layout />,
      children: [
        { path: '/', element: <FeedScreen /> },
        { path: '/news', element: <NewsScreen /> },
        { path: '/mine', element: <MineScreen /> },
        { path: '/create', element: <CreateScreen /> },
        { path: '/rating', element: <RatingScreen /> },
        { path: '/friends', element: <Friends /> },
        { path: '/friends/all', element: <Friends key="all" section="friends" /> },
        { path: '/friends/requests', element: <Friends key="requests" section="requests" /> },
        { path: '/profile', element: <ProfileScreen /> },
        { path: '/trader/:id', element: <TraderScreen /> },
        { path: '/giveaway', element: <GiveawayScreen /> },
        { path: '/market/:id', element: <MarketScreen /> },
        { path: '/market/:id/created', element: <CreatedScreen /> },
        { path: '/notifications', element: <NotificationsScreen /> },
        { path: '/chat/:code', element: <ChatScreen /> },
        { path: '/challenge/new', element: <NewChallengeScreen /> },
        { path: '/challenge/:code', element: <ChallengeScreen /> },
        { path: '*', element: <NotFoundScreen /> },
      ],
    },
  ],
  { basename: website ? '/web' : '/app' },
);
