import type { NewsItem } from './api';
import base from './assets/news-covers.webp';
import events from './assets/news-events.webp';
import matches from './assets/news-matches.webp';
import sport from './assets/news-sport.webp';
import cinema from './assets/news-cinema.webp';
import sound from './assets/news-sound.webp';
import games from './assets/news-games.webp';
import devices from './assets/news-devices.webp';
import future from './assets/news-future.webp';
import world from './assets/news-world.webp';

// Name the tiles in reading order. Several topics can share the same photo.
function tiles(src: string) {
  return Array.from({ length: 9 }, (_, i) => ({ src, x: i % 3, y: Math.floor(i / 3) }));
}

export type Cover = ReturnType<typeof tiles>[number];
type Story = Pick<NewsItem, 'title' | 'headline' | 'category' | 'url' | 'publisher'>;

const [singer, ball, gamepad, cinemaHall, rocket, chip, vinyl, campus, snowfall] = tiles(base);
const [puck, clay, cup, gamer, android, social, tv, hoop, rain] = tiles(events);
const [net, kick, pitch, grass, serve, racket, skater, goalie, basketball] = tiles(matches);
const [gloves, racer, track, skier, skates, volleyball, chess, swimmer, medal] = tiles(sport);
const [popcorn, clapper, reel, premiere, award, filmCamera, remote, streaming, stage] = tiles(cinema);
const [mic, guitar, festival, headphones, record, mixer, studio, creator, podcast] = tiles(sound);
const [controller, arcade, handheld, headset, arena, castle, sciFi, vrPlayer, desktop] = tiles(games);
const [lens, phone, laptop, cpu, gpu, buds, watch, camera, visor] = tiles(devices);
const [brain, network, arm, robot, servers, satellite, launch, developer, microscope] = tiles(future);
const [sun, storm, snow, holiday, fireworks, university, books, lecture, city] = tiles(world);

export const coverSets = {
  football: [ball, pitch, net, kick],
  tennis: [clay, grass, racket, serve],
  hockey: [puck, skater, goalie],
  basketball: [hoop, basketball],
  boxing: [gloves], auto: [racer], athletics: [track], skiing: [skier], figureskating: [skates],
  volleyball: [volleyball], chess: [chess], swimming: [swimmer], sport: [cup, medal],
  esports: [gamer, headset, arena],
  games: [gamepad, controller, arcade, handheld, desktop, headset, gamer],
  fantasy: [castle, controller], scifi: [sciFi, desktop], vr: [vrPlayer, visor],
  cinema: [popcorn, cinemaHall, clapper, reel, filmCamera],
  awards: [award, premiere], series: [remote, streaming, clapper], tv: [tv, studio, stage],
  concert: [singer, mic, guitar, festival], music: [vinyl, headphones, record, mixer],
  podcast: [podcast, studio], social: [social, creator],
  phones: [lens, phone], audio: [buds, headphones], wearables: [watch], photo: [camera],
  graphics: [gpu, desktop], chips: [chip, cpu], computer: [laptop, desktop],
  ai: [brain, network, servers], robotics: [android, robot, arm], software: [developer, laptop, servers],
  space: [rocket, launch], orbit: [satellite, launch], science: [microscope],
  tech: [chip, laptop, servers, developer],
  study: [campus, university, books, lecture],
  winter: [snowfall, snow], rain: [rain, storm], weather: [sun, city], holiday: [holiday, fireworks],
  city: [city, rain],
};
type Topic = keyof typeof coverSets;

// The sport is often missing from both headlines, but present in the source URL.
const sports: [Topic, RegExp][] = [
  ['hockey', /хокке|нхл|кхл|шайб|овечкин|nhl/],
  ['tennis', /теннис|ракетк|уимблдон|челленджер|ролан гаррос|\b(atp|wta)\b/],
  ['basketball', /баскетбол|нба|nba|лига втб/],
  ['volleyball', /волейбол/],
  ['boxing', /бокс|единоборств|\b(mma|ufc)\b|(?:^|[^а-яё])(бой|мма)(?![а-яё])/],
  ['auto', /формул[аыеу][ -]?1|автогон|болид|\bf1\b/],
  ['figureskating', /фигурн.{0,6}катан|фигурист|коротк.{0,4}программ/],
  ['skiing', /лыжн|слалом/],
  ['swimming', /плавани|плов[це]|брасс|баттерфля/],
  ['chess', /шахмат|гроссмейстер/],
  ['athletics', /л[её]гк.{0,4}атлетик|забег|бег на /],
  ['football', /футбол|(?:^|[^а-яё])(гол[аыу]?|апл|рпл)(?![а-яё])|пенальти|ла лиг|лиг[аиуе] чемпионов|мяч|uefa|fifa/],
];

export function coverTopic({ title, category, headline, url, publisher }: Story): Topic {
  const text = (title + ' ' + headline).toLowerCase();
  if (category === 'study') return 'study';
  // Games and sports outlets also cover screen adaptations and box office results.
  if (/оскар|эмми|грэмми|золотой глобус|кинопреми|номинаци/.test(text)) return 'awards';
  if (/сериал|netflix|кинопоиск/.test(text)) return 'series';
  if (/кино|фильм|экранизаци|режисс[её]р|кассов|бокс-офис|аниме|полном метр/.test(text) || publisher === 'film.ru') return 'cinema';

  const section = publisher === 'championat.com' ? url.split('/')[3] : '';
  if (section === 'cybersport' || /киберспорт|counter.strike|dota|valorant|cs ?2|esports|league of legends/.test(text)) return 'esports';
  if (category === 'sport') {
    return sports.find(([key]) => key === section)?.[0]
      ?? sports.find(([, pattern]) => pattern.test(text))?.[0]
      ?? 'sport';
  }

  if (/прокат|(?:собер[её]т|сборы).*уикенд/.test(text)) return 'cinema';
  if (/спутник|орбит|мкс|starlink/.test(text)) return 'orbit';
  if (/виртуальн.{0,4}реальност|\bvr\b|vision pro/.test(text)) return 'vr';
  if (/видеокарт|geforce|radeon|\bgpu\b/.test(text)) return 'graphics';
  if (/смарт[ -]?час|умн.{0,4}час|apple watch|galaxy watch/.test(text)) return 'wearables';
  if (/наушник|airpods|galaxy buds/.test(text)) return 'audio';
  if (/смартфон|айфон|iphone|телефон|galaxy [asz]|esim/.test(text)) return 'phones';
  if (/фотоаппарат|объектив|фотокамер/.test(text)) return 'photo';
  if (/процессор|микросхем|чип|полупроводник|ryzen|\bcpu\b/.test(text)) return 'chips';
  if (/ноутбук|macbook|монитор/.test(text)) return 'computer';
  if (/нейросет|chatgpt|openai|claude|anthropic|искусственн.{0,6}интеллект|(?:^|[^а-яё])ии(?![а-яё])/.test(text)) return 'ai';
  if (category === 'games' || /видеоигр|геймер|playstation|xbox|nintendo|steam deck/.test(text)) {
    if (/ф[эе]нтези|ведьмак|witcher|warcraft|elden ring|monster hunter|might and magic/.test(text)) return 'fantasy';
    if (/киберпанк|cyberpunk|sci-fi|starfield|warframe/.test(text)) return 'scifi';
    return 'games';
  }
  if (/ракет[аыу]|космо|spacex|nasa|starship/.test(text)) return 'space';
  if (/робот|робоп[её]с/.test(text)) return 'robotics';
  if (/микроскоп|лаборатор|биолог|уч[её]ны[ех]/.test(text)) return 'science';
  if (/браузер|приложени|обновлени|windows|linux|android|chrome|программирова/.test(text)) return 'software';
  if (category === 'tech') return 'tech';

  if (/трейлер|эпизод/.test(text)) return 'cinema';
  if (/концерт|фестивал|гастрол/.test(text)) return 'concert';
  if (/чарт|альбом|трек|сингл|пластинк|музык|песн|певиц/.test(text)) return 'music';
  if (/подкаст|радио/.test(text)) return 'podcast';
  if (/шоу|телевиден|эфир|ведущ|первый канал/.test(text)) return 'tv';
  if (/сне[гж]|мороз|метел/.test(text)) return 'winter';
  if (/дожд|лив[ен]|гроз[ауы]|шторм/.test(text)) return 'rain';
  if (/погод|потепле|температур|жар[ауы]/.test(text)) return 'weather';
  if (/ново(год|го года)|новый год|праздник|салют|рождеств/.test(text)) return 'holiday';
  if (/город|метро|небоскр[её]б|транспорт/.test(text)) return 'city';
  return 'social';
}

// Prefer a repeatable choice by market ID. Exhaust each set before reusing a tile.
export function chooseCovers(stories: (Story & { id: number })[]): Cover[] {
  const lastShown = new Map<Cover, number>();
  const lastUse = (cover: Cover) => lastShown.get(cover) ?? -1;
  return stories.map((story, index) => {
    let choices = coverSets[coverTopic(story)];
    if (choices.length === 1 && lastShown.get(choices[0]) === index - 1) {
      choices = story.category === 'sport' ? coverSets.sport : coverSets.tech;
    }
    let chosen = choices[story.id % choices.length];
    for (const cover of choices) {
      if (lastUse(cover) < lastUse(chosen)) chosen = cover;
    }
    lastShown.set(chosen, index);
    return chosen;
  });
}
