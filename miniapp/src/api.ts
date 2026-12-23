import { isWebsitePath } from './website';
// Client for the Mini App JSON API (contract: docs/api.md).
import { tg } from './telegram';

// ---- Types (docs/api.md, section «Типы») ----

export type Money = string;
export type Side = 'yes' | 'no';
export type MarketStatus = 'open' | 'closed' | 'pending' | 'disputed' | 'resolved' | 'annulled';

export interface Limits {
  max_trade: Money;
  market_cap: Money;
  fee_rate: number;
  creation_cost: Money;
  dispute_cost: Money;
  b: number;
  /** Share of the balance allowed per trade (0.2). */
  trade_limit_share?: number;
}

/** What the bot may send (docs/api.md, «Фаза 2»). */
export type NotifyKind = 'results' | 'moves' | 'closing' | 'referral' | 'creator' | 'badges';
/** `badges` (phase 3f) is missing on an older server. */
export type NotifySettings = { [k in Exclude<NotifyKind, 'badges'>]: boolean } & { badges?: boolean };

export interface Me {
  id: number;
  name: string;
  pseudonym: string;
  show_real_name: boolean;
  display_name: string;
  photo_url: string | null;
  balance: Money;
  onboarded: boolean;
  /** Category slugs picked in onboarding («Что тебе интересно?»). */
  interests: string[];
  referral_link: string;
  referred_by: string | null;
  invested: { [marketId: number]: Money };
  limits: Limits;
  /** Phase 2; missing on an older server. */
  notify?: NotifySettings;
  /** Phase 2; missing on an older server. */
  unread_notifications?: number;
  /** AI rules helper (phase 3a); missing on an older server, which means it is off. */
  assist?: AssistState;
  /** Quiet mode (phase 3d): the bot sends only results with payouts and resolution steps; missing on an older server. */
  notify_quiet?: boolean;
  /** Run of days with a forecast (phase 3f, T56); missing on an older server. */
  streak?: Streak;
  /** Rewards (phase 3f, T50); missing on an older server. */
  frame?: Frame | null;
  /** Earned badges in the order they were awarded. */
  badges?: BadgeKind[];
  /** The running contest (18–20.12.2026) for the feed banner; null or missing — none. */
  contest?: Contest | null;
  /** The giveaway (18–30.12.2026, draw 31.12) while it is shown; null or missing — none. */
  giveaway?: GiveawayAnnouncement | null;
}

export interface GiveawayAnnouncement {
  starts_at: string;
  /** Tickets are collected until this moment. */
  ends_at: string;
  draw_at: string;
  /** In the order they are drawn. */
  prizes: string[];
}

export interface GiveawayRules {
  min_stake: Money;
  min_forecasts: number;
  min_markets: number;
  friend_tickets: number;
  friends_cap: number;
  market_tickets: number;
  markets_cap: number;
  market_participants: number;
  day_tickets: number;
  days_cap: number;
}

export interface GiveawayMe {
  /** Enough forecasts in enough markets of other authors. */
  plays: boolean;
  /** Plays and holds tickets (the team plays without them). */
  eligible: boolean;
  excluded: boolean;
  forecasts: number;
  markets: number;
  days: number;
  friends: number;
  big_markets: number;
  tickets: number;
  parts: { friends: number; markets: number; days: number };
}

export interface GiveawayState extends GiveawayAnnouncement {
  collecting: boolean;
  organizer: string;
  /** How the prizes come, e.g. "GTA: San Andreas — на диске для PC."; may be empty. */
  prizes_note: string;
  rules: GiveawayRules;
  me: GiveawayMe;
  participants: number;
  tickets_total: number;
}

export interface Contest {
  /** ISO end of the contest; the banner hides itself after it. */
  ends_at: string;
  /** Different markets a friend needs for the referral reward and to count on «Пригласили». */
  predictions_needed: number;
  reward: Money;
}

/**
 * Notification level of one market (phase 3d): all — moves, «24 часа до конца» and the result;
 * result — only the result; none — the event goes only to the app's inbox.
 */
export type NotifyLevel = 'all' | 'result' | 'none';

export interface Resolution {
  proposed_outcome: Side | 'cancel' | null;
  /** null — the result came without a photo, which is a normal result (phase 3d). */
  evidence_url: string | null;
  note: string;
  dispute_until: string | null;
  can_dispute: boolean;
  /** The result was proposed by a participant, not the author (phase 3d); missing on an older server. */
  by_participant?: boolean;
  /** The creator stayed silent and AI proposed the outcome; the link is in `note` (phase 3e). */
  by_ai?: boolean;
}

export interface SubmarketCard extends MarketCard {
  label: string;
  can_trade?: boolean;
  trade_block?: string | null;
  max_amount?: Money;
  my_position?: Position | null;
  trades?: { side: Side; amount: Money; prob_after: number; at: string; sell: boolean }[];
  top_moves?: TopMove[];
  resolution?: Resolution | null;
}

export interface MarketCard {
  id: number;
  parent_id?: number | null;
  title: string;
  category: string;
  prob: number;
  change_24h: number;
  spark: number[];
  participants: number;
  volume: Money;
  closes_at: string;
  status: MarketStatus;
  outcome: Side | null;
  starred: boolean;
  /** Where my position leans («Твой прогноз»). */
  my_side?: Side | null;
  /** Child binary options for a multiple-choice market. */
  submarkets?: SubmarketCard[];
  recommendation_reason?: string;
  /** Market of a closed chat (phase 3b); null or missing — a public market. */
  chat?: ChatRef | null;
  /** Phase 3b: for the «новый» mark in chat markets; missing on an older server. */
  created_at?: string;
  /** LMSR depth of this market (chat markets have their own). */
  b?: number;
}

export type NewsView = 'active' | 'mine' | 'results';

export interface NewsItem extends Pick<MarketCard, 'id' | 'title' | 'category' | 'closes_at' | 'status' | 'outcome' | 'my_side'> {
  yes_percent: number | null;
  headline: string;
  url: string;
  publisher: string;
  published_at: string;
}

// ---- Closed chats (docs/api.md, «Фаза 3b») ----

/** `code` is the random link code, not the Telegram chat id. */
export interface ChatRef {
  code: string;
  title: string;
}

export interface ChatSpace extends ChatRef {
  /** Latest getChatMemberCount. */
  members: number;
  /** The bot was removed or lost admin rights: no new markets, open ones live until the result. */
  frozen: boolean;
  /** Open markets of the chat (taking predictions or waiting for the result). */
  markets: number;
  volume: Money;
  /** My place in the chat's all-time profit rating; null without resolved predictions in the chat. */
  my_rank: number | null;
  /** Price of a new market in this chat ("40.00" … "200.00"). */
  creation_cost: Money;
  /** Market depth at this price: floor(price / ln 2). */
  b: number;
  /** AI rules helper for this chat's markets. */
  assist: boolean;
  /** t.me/<bot>/<app>?startapp=chat_<code> */
  link: string;
}

export interface Position {
  yes_shares: string;
  no_shares: string;
  spent: Money;
  value: Money;
  payout_if_yes: Money;
  payout_if_no: Money;
}

export type SubmarketDetail = SubmarketCard;

export interface SettlementReceipt {
  lines: { kind: string; label: string; amount: Money }[];
  total: Money;
  hold_comparison?: {
    actual: Money;
    if_held: Money;
    difference: Money;
    sales_count: number;
  } | null;
}

export interface MarketDetail extends MarketCard {
  criteria: string;
  resolves_at: string;
  created_at: string;
  author: {
    display_name: string;
    photo_url: string | null;
    resolved: number;
    disputes_lost: number;
    /** Markets of the author resolved by participants (phase 3d); missing on an older server. */
    resolved_by_participants?: number;
    resolved_by_ai?: number;
    /** Last week's top-3 frame (spec E12.3); missing on an older server. */
    frame?: Frame | null;
  };
  is_creator: boolean;
  can_trade: boolean;
  /** Why trading is not possible, in Russian; null when it is. */
  trade_block?: string | null;
  /** How much can be staked right now (trade limit, per-market cap, balance). */
  max_amount: Money;
  settlement_receipt?: SettlementReceipt | null;
  my_position: Position | null;
  trades: { side: Side; amount: Money; prob_after: number; at: string; sell: boolean }[];
  /** Up to 3 sharpest single-trade price moves, anonymous (phase 2; may be missing). */
  top_moves?: TopMove[];
  resolution: Resolution | null;
  /** The bell of the market card (phase 3d); missing on an older server. */
  notify_level?: NotifyLevel;
  /** «Карточка-хвастовство» (T49): finished with an outcome, not a chat's market, my net result > 0. */
  can_brag?: boolean;
  /** Finished market only (T49): up to 3 open markets of the general feed, «Сейчас открыто». */
  open_now?: MarketCard[];
}

/** POST /markets/{id}/brag (T49); a 503 carries `text` too, for the t.me/share fallback. */
export interface BragResult {
  prepared_message_id: string;
  /** «Угадал с шансом 12%, +340 монет» and the question, without the link. */
  text: string;
}

export interface TopMove {
  at: string;
  from: number;
  to: number;
}

export interface Quote {
  side: Side;
  amount: Money;
  fee: Money;
  /** What will actually be charged (<= amount). */
  cost: Money;
  shares: string;
  payout_if_win: Money;
  prob_before: number;
  prob_after: number;
  max_amount: Money;
}

export interface TradeResult {
  balance: Money;
  market: MarketDetail;
  trade: { side: Side; shares: string; cost: Money; fee: Money };
  /** Purchase only (T56): the forecast bonus of the first purchase of the day; a repeated request returns it again. */
  granted?: Grant;
}

export interface LedgerEntry {
  kind: string;
  label: string;
  amount: Money;
  at: string;
  market: { id: number; title: string } | null;
}

export interface Grant {
  /** `forecast` comes only with a purchase (T56); the others with POST /api/session. */
  kind: 'starter' | 'daily' | 'insurance' | 'forecast';
  amount: Money;
  /** Forecast bonus only (T56): which day of the run of forecasts this is. */
  streak?: number;
  /** Forecast bonus only (T56): the bonus for tomorrow's forecast. */
  tomorrow?: Money;
}

/** Run of days with a forecast (phase 3f, spec E12.1, T56). */
export interface Streak {
  /** Days in a row with a purchase of 10+ coins: today included, or the live run up to yesterday. */
  days: number;
  /** The bonus for the next forecast (5, 10, … 30). */
  tomorrow: Money;
}

export interface Session {
  me: Me;
  new_account: boolean;
  granted: Grant[];
}

export interface Category {
  slug: string;
  label: string;
}

export type EventName =
  | 'share'
  | 'onboarding_done'
  | 'onboarding_skip'
  | 'open_bot'
  | 'feed_impression'
  | 'market_open'
  /** Left «О чём спорим?» for the wizard (phase 3d): props.reason — "manual" | "unavailable". */
  | 'oneline_wizard';

export type NoticeGroup = 'mine' | 'pay' | 'markets';
export type NoticeFilter = 'all' | NoticeGroup;

export interface Notice {
  id: number;
  kind: NotifyKind | string;
  group: NoticeGroup;
  title: string;
  text: string;
  at: string;
  read: boolean;
  market: { id: number; title: string } | null;
  /** Also accept explicit receipt actions from the previous API during a rolling update. */
  action: 'resolve' | 'market' | 'receipt' | null;
}

export interface NoticesResponse {
  items: Notice[];
  unread: number;
}

export type MarketSort = 'recommended' | 'hot' | 'new' | 'soon' | 'friends' | 'archive';
export type HistoryPeriod = 'd' | 'w' | 'm' | 'all';

export interface MineResponse {
  positions: (MarketCard & { position: Position })[];
  watched: MarketCard[];
  created: (MarketCard & { fee_expected: Money; needs_resolution: boolean; resolve_link: string })[];
}

/** Aggregates only: nobody's trades are exposed. */
export interface RatingRow {
  rank: number;
  value: string;
  /** Resolved predictions in the period. */
  predictions: number;
  /** Share of correct ones, 0..1; null without resolved predictions. */
  accuracy: number | null;
  /** Profit in the period, bonuses excluded. */
  profit: Money;
  /** «Пригласили» (by=invites): friends who joined in the period and of them counted ones. */
  invited?: number;
  counted?: number;
}

export interface RatingResponse {
  items: (RatingRow & RatingPerson)[];
  me: (Omit<RatingRow, 'rank'> & RatingRewards & { rank: number | null }) | null;
  /** Resolved predictions needed for the overall accuracy rating. */
  min_resolved: number;
  /** «Топ-3 прошлой недели» (phase 3f); missing on an older server and in chat ratings. */
  honor?: Honor;
  /** Full days left in the calendar week (phase 3f); missing on an older server. */
  week_ends_in_days?: number;
  /** «Пригласили» only: markets a friend needs to count and the referral reward. */
  predictions_needed?: number;
  reward?: Money;
}

export interface CalibrationBucket {
  /** Middle of the price bucket, percent: 10, 30, 50, 70, 90. */
  price: number;
  count: number;
  hits: number;
}

export interface BestPrediction {
  market: { id: number; title: string };
  side: 'yes' | 'no';
  /** Price of the bought side at purchase, 0..1. */
  price: number;
  gain: Money;
}

export interface ReferralSummary {
  /** People who came by my link. */
  invited: number;
  /** Friends a reward was received for. */
  rewarded: number;
  /** Coins received for friends. */
  earned: Money;
  /** Reward for each side, "300.00". */
  reward: Money;
  /** Predictions in different markets a friend needs (5). */
  predictions_needed: number;
}

export interface CategoryStat {
  slug: string;
  label: string;
  predictions: number;
  correct: number;
  accuracy: number | null;
  profit: Money;
}

export interface ProfileHistoryPoint {
  t: string;
  balance: Money;
  /** Realized profit without bonuses. */
  profit: Money;
}

export interface ProfileResponse {
  me: Me;
  stats: {
    profit: Money;
    accuracy: number | null;
    correct: number;
    evaluated: number;
    /** Place in the all-time profit rating. */
    rank: number | null;
    predictions: number;
    markets_created: number;
    disputes_lost: number;
  };
  joined_at: string | null;
  invited: number;
  calibration: CalibrationBucket[];
  best_prediction: BestPrediction | null;
  balance_history: { t: string; balance: Money }[];
  ledger: LedgerEntry[];
  /** Phase 2 fields; missing on an older server. */
  referral?: ReferralSummary;
  categories?: CategoryStat[];
  best_predictions?: BestPrediction[];
  /** Phase 3f: all seven badges with hints; missing on an older server. */
  badges?: BadgeView[];
  /** Phase 3f: the run of days with a forecast; missing on an older server. */
  streak?: Streak;
}

// ---- Rewards (docs/api.md, «Фаза 3f», spec E12; T50) ----

/** Frame of last week's top 3 (E12.3); kept for the whole next week. */
export type Frame = 'gold' | 'silver' | 'bronze';

export type BadgeKind = 'first' | 'prophet' | 'against' | 'judge' | 'leader' | 'duel' | 'optimist';

export interface BadgeView {
  kind: BadgeKind;
  /** «Первая кровь», «Пророк», … */
  title: string;
  /** What it is for; for one not earned yet — a hint with progress: «3 из 5 верных подряд». */
  hint: string;
  earned: boolean;
  /** Always null in someone else's profile: the time of a badge could give away a side. */
  awarded_at: string | null;
}

export interface HonorPlace {
  place: 1 | 2 | 3;
  display_name: string;
  photo_url: string | null;
  /** Profit of that week on the public feed. */
  profit: Money;
  is_me: boolean;
}

export interface Honor {
  week_start: string;
  /** Empty until a snapshot exists or nobody qualified; fewer than three places is possible. */
  places: HonorPlace[];
}

/** Fields the general rating adds to its rows (phase 3f); missing on an older server and in chat ratings. */
export interface RatingRewards {
  frame?: Frame | null;
}

export interface RatingPerson extends RatingRewards {
  display_name: string;
  photo_url: string | null;
  is_me: boolean;
  /**
   * Trader id for opening their profile (GET /api/traders/{id}). Not in the contract yet:
   * without it the row is not a link.
   */
  id?: number;
}

/** Someone else's profile (GET /api/traders/{id}): only earned badges, without dates. */
export interface TraderProfile {
  id: number;
  display_name: string;
  photo_url: string | null;
  frame?: Frame | null;
  badges?: BadgeView[];
}

// ---- Quick market creation (docs/api.md, «Фаза 3a») ----

export interface AssistState {
  /** False: no key on the server or the helper is switched off; no helper card then. */
  enabled: boolean;
  /** Suggestions left today. */
  left: number;
}

export interface AssistResult {
  /** A clearer wording; null when the question is unambiguous already. */
  question: string | null;
  /** Why it was clarified, in one sentence. */
  why: string | null;
  criteria: string;
  /** Category slug from GET /api/categories. */
  category: string;
  closes_at: string;
  resolves_at: string;
  left: number;
  /** For «кто из…» (phase 3d): 2–10 answer options; null or missing — a ДА/НЕТ market. */
  options?: string[] | null;
  /** Phase 3e: what proves the outcome publicly, a name without a link; null — a local event. */
  public_source?: string | null;
}

/** Forbidden topic: nothing is filled in. */
export interface AssistWarning {
  warning: 'forbidden';
  text: string;
  left: number;
}

export function isAssistWarning(value: AssistResult | AssistWarning): value is AssistWarning {
  return 'warning' in value;
}

export interface TemplateBlank {
  key: string;
  label: string;
  type: 'text' | 'date' | 'number';
  placeholder: string;
  /** Shown in the question while the blank is empty: "[предмет]". */
  hint: string;
}

export interface MarketTemplate {
  id: string;
  category: string;
  /** "Сдам ли {subject} на 4 или 5 до {date}?" */
  text: string;
  /** Uses the same {key} blanks. */
  criteria: string;
  blanks: TemplateBlank[];
}

/**
 * How the creator treated the helper's suggestion (analytics only): accepted / edited / undone in
 * the wizard; oneline / oneline_edited — created from «О чём спорим?» as is or after editing (phase 3d).
 */
export type AssistOutcome = 'accepted' | 'edited' | 'undone' | 'oneline' | 'oneline_edited';

/** Market from a chat message (spec E9.4), opened by startapp=draft_<code> (phase 3d). */
export interface MarketDraftView {
  code: string;
  chat: ChatRef;
  title: string;
  criteria: string;
  category: string | null;
  closes_at: string | null;
  resolves_at: string | null;
  /** [] — a ДА/НЕТ market. */
  options: string[];
  /** false — the helper did not help: only the title (the message text) is filled. */
  assisted: boolean;
  /** The market of this draft is created already (by the button in the chat or earlier in the app). */
  market_id: number | null;
}

export interface CreateMarketData {
  title: string;
  criteria: string;
  category: string;
  closes_at: string;
  resolves_at: string;
  assist?: AssistOutcome;
  /** Id of the template the market was made from. */
  template?: string;
  /** Code of the closed chat the market is for (phase 3b). */
  chat?: string;
  /** Option names for multiple-choice markets. */
  options?: string[];
  /** Only with `chat`: the bot announces the market in the chat (phase 3d, spec E8.4). */
  announce?: boolean;
  /** Code of the chat draft the market is made from (phase 3d, spec E9.4). */
  draft?: string;
  /** «Итог проверит ИИ» (phase 3e, spec E4): only a public YES/NO market. */
  ai_check?: boolean;
  ai_source?: string;
  /** The chat price on the button; if it has moved the server refuses with 409 and charges nothing. */
  expected_cost?: number;
}

// ---- Transport ----

export class ApiError extends Error {
  readonly status: number;
  /** The error's JSON body, e.g. the brag card's fallback `text` with a 503 (T49). */
  readonly data: unknown;

  constructor(status: number, message: string, data: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

type Query = Record<string, string | number | undefined | null>;

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

export async function fetchMarketEvidence(url: string, signal: AbortSignal): Promise<Blob> {
  if (!/^\/api\/markets\/\d+\/evidence$/.test(url)) {
    throw new Error('Недопустимый адрес доказательства.');
  }
  const headers: Record<string, string> = { 'ngrok-skip-browser-warning': '1' };
  const initData = tg.initData;
  if (initData) headers.Authorization = `tma ${initData}`;
  const response = await fetch(url, { headers, signal, cache: 'no-store', redirect: 'error' });
  if (!response.ok) throw new Error('Доказательство недоступно.');
  const photo = await response.blob();
  if (!photo.type.startsWith('image/')) throw new Error('Файл доказательства не является фото.');
  return photo;
}

export async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  // The header lets API calls pass ngrok's free-tier browser warning during development; others ignore it.
  const headers: Record<string, string> = { Accept: 'application/json', 'ngrok-skip-browser-warning': '1' };
  const initData = tg.initData;
  if (typeof window !== 'undefined' && isWebsitePath(window.location.pathname)) {
    headers['X-Market-Client'] = 'web';
    const csrf = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1];
    if (csrf) headers['X-CSRFToken'] = csrf;
  } else if (initData) headers.Authorization = `tma ${initData}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'Нет соединения. Проверьте интернет и попробуйте ещё раз.');
  }

  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error =
      data && typeof data === 'object' && 'error' in data && typeof data.error === 'string'
        ? data.error
        : 'Что-то пошло не так. Попробуйте ещё раз.';
    throw new ApiError(response.status, error, data);
  }
  return data as T;
}

// Bound both response headers and JSON decoding. Never replay a mutation.
async function startupRequest<T>(method: string, path: string, message: string, body?: unknown): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new ApiError(0, message));
      controller.abort();
    }, 15000);
  });
  try {
    return await Promise.race([request<T>(method, path, body, controller.signal), deadline]);
  } finally {
    clearTimeout(timer);
  }
}

async function openSession(startParam?: string): Promise<Session> {
  const session = await startupRequest<Session>(
    'POST', '/session', 'Сервер не ответил за 15 секунд. Повторите вход.',
    startParam ? { start_param: startParam } : {},
  );
  if (!session?.me || !Array.isArray(session.granted)) {
    throw new ApiError(0, 'Сервер не вернул данные профиля. Повторите вход.');
  }
  return session;
}

function newRequestKey(): string {
  return crypto.randomUUID();
}

// ---- Endpoints ----

export type ChallengeStatus = 'open' | 'active' | 'disputed' | 'finished' | 'cancelled';
export type ChallengeRole = 'author' | 'opponent' | 'guest';
export type ChallengeAnswer = Side | 'cancel';

/** 1-on-1 challenge (phase 3e, spec E11; docs/api.md «Фаза 3e»). */
export interface Challenge {
  code: string;
  title: string;
  criteria: string;
  role: ChallengeRole;
  /** For a guest — the side they would get. */
  my_side: Side;
  stake: Money;
  pot: Money;
  prize: Money;
  resolves_at: string;
  expires_at: string;
  status: ChallengeStatus;
  author_name: string;
  opponent_name: string | null;
  link: string | null;
  can_accept: boolean;
  can_cancel: boolean;
  can_answer: boolean;
  my_answer: ChallengeAnswer | null;
  rival_answer: ChallengeAnswer | null;
  answer_until: string | null;
  dispute_cost: Money;
  proof_until: string | null;
  outcome: ChallengeAnswer | null;
  result: 'won' | 'lost' | 'refunded' | null;
  payout: Money | null;
  closed_reason: string | null;
}

export interface ChallengeLimits {
  min_stake: Money;
  max_stake: Money;
  fee: string;
  min_hours: number;
  max_days: number;
  accept_hours: number;
}

export interface ChallengeReply {
  challenge: Challenge;
  balance: Money;
}

export interface CreateChallengeData {
  title: string;
  criteria: string;
  side: Side;
  stake: number;
  resolves_at: string;
}

/** «Колесо дня» (phase 3f, spec E12.2; docs/api.md «Фаза 3f»). */
export interface WheelPrize {
  prize: Money;
  /** Share from 0 to 1; the slices are drawn by it. */
  chance: number;
}

export interface WheelState {
  unlocked: boolean;
  spun: Money | null;
  /** In the order of the slices, clockwise from the pointer. */
  prizes: WheelPrize[];
}

export const api = {
  wheel: () => request<WheelState>('GET', '/wheel'),
  spinWheel: () => request<{ prize: Money; balance: Money; wheel: WheelState }>('POST', '/wheel/spin'),
  challenges: () => request<{ challenges: Challenge[]; limits: ChallengeLimits }>('GET', '/challenges'),
  challenge: (code: string) => request<ChallengeReply>('GET', `/challenges/${encodeURIComponent(code)}`),
  createChallenge: (data: CreateChallengeData, request_key: string = newRequestKey()) =>
    request<ChallengeReply>('POST', '/challenges', { ...data, request_key }),
  acceptChallenge: (code: string) => request<ChallengeReply>('POST', `/challenges/${encodeURIComponent(code)}/accept`),
  cancelChallenge: (code: string) => request<ChallengeReply>('POST', `/challenges/${encodeURIComponent(code)}/cancel`),
  answerChallenge: (code: string, answer: ChallengeAnswer) =>
    request<ChallengeReply>('POST', `/challenges/${encodeURIComponent(code)}/answer`, { answer }),
  shareChallenge: (code: string) =>
    request<{ prepared_message_id: string }>('POST', `/challenges/${encodeURIComponent(code)}/share`),
  reportChallenge: (code: string, reason?: string) =>
    request<{ ok: true }>('POST', `/challenges/${encodeURIComponent(code)}/complaint`, { reason }),
  session: openSession,

  me: () => request<Me>('GET', '/me'),

  updateMe: (patch: {
    pseudonym?: string;
    show_real_name?: boolean;
    onboarded?: boolean;
    interests?: string[];
    notify?: Partial<NotifySettings>;
    notify_quiet?: boolean;
  }) => request<Me>('PATCH', '/me', patch),

  notifications: (filter: NoticeFilter = 'all') =>
    request<NoticesResponse>('GET', withQuery('/notifications', { filter })),

  /** Without ids marks everything read. */
  readNotifications: (ids?: number[]) =>
    request<{ unread: number }>('POST', '/notifications/read', ids ? { ids } : {}),

  profileHistory: (period: HistoryPeriod = 'm') =>
    request<{ points: ProfileHistoryPoint[] }>('GET', withQuery('/profile/history', { period })),

  /** Prepared message for Telegram.WebApp.shareMessage; 503 when Telegram is unavailable. */
  shareMarket: (id: number) => request<{ prepared_message_id: string }>('POST', `/markets/${id}/share`),

  /** «Карточка-хвастовство» (T49): 400 — nothing to brag about, 503 — Telegram is unavailable (`text` in the body). */
  brag: (id: number) => request<BragResult>('POST', `/markets/${id}/brag`),

  categories: () => request<Category[]>('GET', '/categories'),
  news: (view: NewsView) => request<{ items: NewsItem[] }>('GET', withQuery('/news', { view })),

  markets: async (params: { category?: string; q?: string; sort?: MarketSort; page?: number } = {}) => {
    // `total`: markets matching the filters; the feed shows search and topics from 100 (feedFilters.ts).
    const feed = await startupRequest<{ items: MarketCard[]; next_page: number | null; total?: number }>(
      'GET', withQuery('/markets', params), 'Сервер не ответил за 15 секунд.',
    );
    if (!Array.isArray(feed?.items)) throw new ApiError(0, 'Сервер не вернул список рынков.');
    return feed;
  },

  market: (id: number) => request<MarketDetail>('GET', `/markets/${id}`),

  history: (id: number, period: HistoryPeriod = 'w') =>
    request<{ points: { t: string; p: number }[] }>('GET', withQuery(`/markets/${id}/history`, { period })),

  quote: (id: number, side: Side, amount: Money) => request<Quote>('POST', `/markets/${id}/quote`, { side, amount }),

  /** request_key makes the purchase idempotent; pass the same key when retrying. */
  buy: (id: number, side: Side, amount: Money, request_key: string = newRequestKey(), friends_counted = true, friends_shared = true) =>
    request<TradeResult>('POST', `/markets/${id}/buy`, { side, amount, request_key, friends_counted, friends_shared }),

  sell: (id: number, side: Side, shares: string) => request<TradeResult>('POST', `/markets/${id}/sell`, { side, shares }),

  /** The star sets the level to «all»; removing it drops the explicit choice (phase 3d). */
  star: (id: number, starred: boolean) =>
    request<{ starred: boolean; notify_level?: NotifyLevel }>('POST', `/markets/${id}/star`, { starred }),

  /** The bell of the market card (phase 3d); for an option of a multiple-choice market it applies to the whole market. */
  setNotifyLevel: (id: number, level: NotifyLevel) =>
    request<{ level: NotifyLevel }>('POST', `/markets/${id}/notify`, { level }),
  dismissMarket: (id: number, dismissed = true) => request<{ dismissed: boolean }>('POST', `/markets/${id}/dismiss`, { dismissed }),
  resetHiddenMarkets: () => request<{ restored: number }>('POST', '/feed/reset-hidden'),

  report: (id: number, reason?: string) => request<{ ok: true }>('POST', `/markets/${id}/report`, { reason }),

  /** request_key makes creation idempotent; pass the same key when retrying the same submission. */
  createMarket: (data: CreateMarketData, request_key: string = newRequestKey()) =>
    request<{
      market: MarketDetail | null;
      publication?: string;
      draft_id?: number;
      balance: Money;
      /** Whether the bot's note about the outcome reached the creator; null on a replayed request, absent on an older server. */
      bot_notified?: boolean | null;
    }>('POST', '/markets', { ...data, request_key }),

  publicationDrafts: () => request<{ items: { id: number; title: string; state: string; label: string; at: string }[] }>('GET', '/publication-drafts'),

  /**
   * AI rules helper; 429 — the daily limit is used up, 503 — off or the model did not answer.
   * `mode: "oneline"` — the «О чём спорим?» screen (phase 3d).
   */
  assist: (title: string, category?: string, chat?: string, mode?: 'oneline') =>
    request<AssistResult | AssistWarning>('POST', '/assist', {
      title,
      ...(category ? { category } : {}),
      ...(chat ? { chat } : {}),
      ...(mode ? { mode } : {}),
    }),

  /** Draft of a market from a chat message; 404 — someone else's, expired or not a member of the chat. */
  chatDraft: (code: string) => request<MarketDraftView>('GET', `/drafts/${encodeURIComponent(code)}`),

  templates: () => request<MarketTemplate[]>('GET', '/templates'),

  /** Up to 3 open markets with a similar question; `q` of at least 10 characters. */
  similarMarkets: (q: string) => request<{ items: MarketCard[] }>('GET', withQuery('/markets/similar', { q })),

  mine: () => request<MineResponse>('GET', '/mine'),

  rating: (
    params: { scope?: 'all' | 'friends'; by?: 'profit' | 'accuracy' | 'invites' | 'intuition'; period?: 'week' | 'month' | 'all' } = {},
  ) => request<RatingResponse>('GET', withQuery('/rating', params)),

  profile: () => request<ProfileResponse>('GET', '/profile'),

  /** «Розыгрыш»: my tickets, the rules and the totals; 404 when there is no giveaway. */
  giveaway: () => request<GiveawayState>('GET', '/giveaway'),

  /** Someone else's profile (phase 3f); 404 — unknown trader. */
  trader: (id: number) => request<TraderProfile>('GET', `/traders/${id}`),

  /** Chats where I am a member by the last check; no requests to Telegram. */
  chats: () => request<{ items: ChatSpace[] }>('GET', '/chats'),

  /** Checks the membership; 404 — unknown code, not a member or left. */
  chat: (code: string) => request<ChatSpace>('GET', `/chats/${encodeURIComponent(code)}`),

  chatMarkets: (code: string, page = 1) =>
    request<{ items: MarketCard[]; next_page: number | null; total: number }>(
      'GET',
      withQuery(`/chats/${encodeURIComponent(code)}/markets`, { page }),
    ),

  chatRating: (code: string, by: 'profit' | 'accuracy' = 'profit', period: 'week' | 'month' | 'all' = 'all') =>
    request<RatingResponse>('GET', withQuery(`/chats/${encodeURIComponent(code)}/rating`, { by, period })),

  event: (name: EventName, props?: Record<string, unknown>) => request<{ ok: true }>('POST', '/events', { name, props }),
};

export { newRequestKey };
