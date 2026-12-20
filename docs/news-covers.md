# Обложки новостей

[Посмотреть все 90 обложек](mockups/news/covers.html) · [На телефоне](mockups/news/mobile.webp) · [На компьютере](mockups/news/desktop.webp)

Десять наборов по девять кадров созданы заранее во встроенном ImageGen. Каждый набор хранится в одном файле WebP с сеткой 3 × 3. При публикации и просмотре новостей приложение не обращается к генератору изображений.

[Правила подбора](../miniapp/src/newsCovers.ts) учитывают вопрос, заголовок, категорию и источник. Если в заголовке «Чемпионата» есть только фамилии и счёт, вид спорта подскажет адрес статьи. Картинка иллюстрирует тему. Факты проверяем по ссылке на источник.

Номер прогноза задаёт начальный вариант. Если кадр уже встречался, лента сначала использует остальные подходящие варианты. Для узкой темы с одной картинкой при повторе подряд берём общую обложку спорта или технологий. Смена порядка карточек может изменить подбор.

[Лента](../miniapp/src/screens/News.tsx) загружает первую обложку сразу, остальные — когда до карточки остаётся 240 пикселей. Браузеры без `IntersectionObserver` загружают все наборы для показанных карточек. Файлы раздаются с домена приложения.

## Промпты

Восемь тематических наборов используют общее начало. Для каждого набора добавьте к нему описание девяти сцен из его раздела. Готовые изображения переведены в WebP через `cwebp`.

```text
Create a single square, edge-to-edge PHOTOGRAPHIC SPRITE ATLAS for a premium news app. Strict 3 by 3 grid, NINE independent perfectly square cinematic photographs. Exact cuts at one third and two thirds horizontally and vertically. No margins, no gutters, no lines, no captions. Images touch but no object or background crosses a cut.
Each square is a strong stand-alone editorial cover for a mobile phone. Arrange the most recognizable large subject centered horizontally around 35 percent down in each square, composed to crop vertically OR horizontally. High contrast, visible clean silhouettes, believable optics, dramatic directional light, tactile realistic detail, bold distinct colors, a little film grain. Keep the bottom third calmer and dark for type which will be added later. Full-bleed images only. No lettering, numbers, watermarks, logos, ads, brands, trademarked mascots, or recognizable people. Any athletes or performers are adults, distant or turned away. Do not repeat scenes.
```

### [Футбол, теннис и хоккей](../miniapp/src/assets/news-matches.webp)

```text
Top left: The instant a classic white and black soccer ball strikes white goal netting, bulging silk mesh curving around the ball, lime green pitch and brilliant cobalt stadium night beyond, dynamic close-up.
Top middle: Low view from behind a football attacker, a bright orange boot approaching a white soccer ball on wet emerald turf splashing water, golden sunset rim, goal far beyond.
Top right: A stadium glowing like a jewel at night, aerial close view straight down over a bright green striped SOCCER pitch, half-way circle and packed stands, streaks of brilliant white stadium lights.
Middle left: Sunlit green tennis grass court, low intimate view of a yellow tennis ball sitting on the strings of a professional racket on lush grass, blue and white rim. Clean fresh greens.
Center: Adult tennis player from behind in white, captured at full extension leaping to serve on a bright cobalt blue tennis court, orange sunset light. Bright yellow ball above racket, anatomically natural pose.
Middle right: Extreme close up of a bright fuzzy tennis ball compressing the strings of a vivid red tennis racquet, particles flying off to the sides, dark purple background with bright rim light.
Bottom left: Back view low to ice of a professional ice hockey skater in plain deep-red jersey, dark helmet and pads rushing forward on a white rink, ice shards glistening under hard white spotlights. No numbers.
Bottom middle: Front-on close view of an ice hockey goalie in a blank matte white goalkeeper mask with metal protective cage, bulky blue jersey and pads, chilling ice blue arena bokeh behind.
Bottom right: Big orange basketball perfectly balanced on the raised fingertips of a silhouetted adult hand, glowing outdoor court with a hoop at sunset, peach and violet sky.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Соревнования](../miniapp/src/assets/news-sport.webp)

```text
Top left: Two large classic crimson leather boxing gloves hanging by their laces inside a dim boxing gym. Dramatic spotlight from above, red ring ropes behind, smoky cool shadows.
Top middle: Unbranded sleek bright orange open-wheel single seat formula racing car accelerating on a curving racetrack, motion blur, sunlit red and white kerb, dynamic close low angle.
Top right: Close up of neon yellow track running spikes attached to the feet of one sprinter in starting blocks on a rich red rubber running track, low angle, orange rim light, track lane markings in perspective.
Middle left: One alpine skier in dark teal outerwear and helmet carving through brilliant white powder, dramatic mountain peaks behind, golden morning light, deep blue sky. Sharp frozen snow spray.
Center: Professional white figure skates with silver blades cutting a clean deep curve in the ice under violet arena lights, glittering spray, only feet and lower legs.
Middle right: A blue yellow and white volleyball suspended just above the top of a professional volleyball net, indoor arena, turquoise and gold floodlights, shallow depth of field.
Bottom left: Intense close-up of a highly detailed ebony chess knight among ivory chess pieces on a dark polished chessboard, dramatic golden rim light, black and amber.
Bottom middle: Dynamic side view of an adult competition swimmer in an opaque aquamarine racing suit, swim cap and goggles breaking the surface of an azure pool, splash and underwater sunbeams, fully clothed.
Bottom right: Big round plain gold medal hanging from a vivid blue ribbon high over a shadowy stadium, abstract subtle radial engraving, amber confetti and white spotlights, no rings or insignia.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Кино и сериалы](../miniapp/src/assets/news-cinema.webp)

```text
Top left: Classic red-and-cream striped bucket of hot buttered popcorn on plush crimson velvet seats in a cinema, gold projector bokeh.
Top middle: One black classic movie clapperboard with white diagonal stripes on hinged top, completely blank slate, warmly lit hazy movie set at blue hour.
Top right: Close angled view of an analog brushed metal motion picture reel, loose bronze translucent filmstrip coils with sprockets, golden back light.
Middle left: Glamorous film premiere, velvet ropes and brass stanchions down both sides of a scarlet red carpet into dazzling white camera flashes, no people visible up close.
Center: One beautiful tall modern cut glass star award on a black plinth, brilliant amber highlights and cascading glittering particles on dark blue.
Middle right: Professional motion picture camera and matte box in crisp side silhouette filming a lone distant actor in warm sandy sunlight on location, teal flare.
Bottom left: Movie night, close-up of TV remote control in a hand pointed to a bright out-of-focus widescreen TV in a cozy amber and violet living room.
Bottom middle: A wall of vivid colorful subtly blurred glowing movie thumbnails on a curved streaming screen, tiny abstract landscapes and anonymous silhouettes of people, no text or icons, deep midnight blue surroundings.
Bottom right: Stunning television show stage, concentric circular golden arch lights and empty glossy round podium with spotlights in plum violet haze.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Музыка и эфир](../miniapp/src/assets/news-sound.webp)

```text
Top left: Large silver vintage concert microphone on a stand front and center in sharp focus, dazzling sea of audience lights, teal spotlight and deep blue stage smoke.
Top middle: A red electric guitar with chrome pickups played live by an adult musician in a denim jacket, tight crop on the instrument, amber and magenta stage light.
Top right: Wide summer outdoor music festival at sunset, outdoor main stage, fans' raised hands silhouetted in the crowd against pink spotlights and the last of the orange sun.
Middle left: A pair of vivid yellow over-ear headphones resting on a dark teal table with warm sun streaks and a moody shadow.
Center: Macro of a translucent cherry red vinyl disc spinning with blank center, chrome tonearm, saturated ruby glow against dark indigo.
Middle right: Close-up down the rows of physical mixing desk faders, glowing orange and aqua control lights, dark recording studio, shallow depth of field.
Bottom left: Television broadcast camera in foreground with a blurred dazzling row of cyan studio beams and two distant adult presenter silhouettes in a TV studio.
Bottom middle: A smartphone in a lit circular ring light on a tripod filming a content creator's colorful violet studio. Back of phone faces the viewer, no person.
Bottom right: Professional black podcast microphone with acoustic grille on an articulated boom arm, cozy recording room with soft warm bulbs and wood panelling, no people.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Игры и киберспорт](../miniapp/src/assets/news-games.webp)

```text
Top left: Bold extreme close-up of a matte cherry-red generic console gamepad, twin black sticks and blank keys against moody red and cyan studio lighting.
Top middle: An old school arcade cabinet control panel in close-up with a large glossy red ball top arcade joystick and three yellow buttons lit by the green and pink glow of an arcade hall.
Top right: Modern generic handheld portable game console with two joysticks, a bright charming landscape of green mountains on the screen, on an orange sunlit surface.
Middle left: Glossy pale-lime gaming headphones on a dark mechanical keyboard with glowing luminous green keycaps, in a gaming room, dramatic specular details, close.
Center: Immense indoor e-sports competition, wide view from spectator seats, centered stage with two teams seated at facing rows of computers, dazzling blue laser beams, giant empty orange neon hexagon above center stage.
Middle right: Ultra detailed fantasy game world of a slender cluster of stone castle spires on a craggy ridge above pines and a vast waterfall at misty violet dawn, original design, spectacular photoreal concept art.
Bottom left: Vivid futuristic game world, tiny flying vehicle in front of a huge orange sun between towers of a neon turquoise cyberpunk metropolis, no signs, crisp cinematic concept art.
Bottom middle: Adult player seen in silhouette from the side in a bright white virtual reality visor, soft swirling vivid blue and violet light trails, dark room.
Bottom right: A cozy gaming setup in a modern attic by night, ultrawide curved desktop monitor showing a radiant orange alpine valley reflected on a lake, gaming keyboard and PC tower with bright orange fans.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Гаджеты и компьютеры](../miniapp/src/assets/news-devices.webp)

```text
Top left: Extreme tactile macro of camera lenses in the upper corner of a modern brushed titanium smartphone, polished optical glass with blue highlights, silver and deep ultramarine.
Top middle: Thin new luminous orange smartphone with a vivid abstract wave wallpaper centered and tilted against a graphic warm peach seamless background, strong shadows.
Top right: An elegant silver open laptop with a turquoise abstract flowing waves screen, angled side view over a walnut desk against a dusky teal background, warm window light.
Middle left: A powerful miniature computer processor in gold and iridescent copper, warm microscopic etched patterns on the die, placed on a dark motherboard, low macro shot.
Center: Close perspective on a black graphics card with three shiny turbine fans on the desk in the purple glow of an open custom PC.
Middle right: Two beautiful simple white wireless earbuds in an open white charging case on soft lilac background with hard diagonal shadow, realistic premium product photograph.
Bottom left: Close-up of a modern round dark titanium smart watch with orange strap and bright geometric fitness rings on an industrial textured black background, no writing.
Bottom middle: A beautifully crafted professional mirrorless camera in black leather texture with a very large lens, golden reflection and sharp light, warm wood table, shallow focus.
Bottom right: Sleek generic mixed reality headset, white wraparound visor mirrored black front with subtle blue glints, lying on dark blue plinth under cool pool of light.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [ИИ, космос и наука](../miniapp/src/assets/news-future.webp)

```text
Top left: Brilliant intricate artificial neural network like glowing filaments of gold and cyan light arranged as a large human brain floating above dark mirrored surface, strong side view, lifelike detail, deep blue studio background.
Top middle: Beautiful abstract artificial intelligence sculpture made of fibers of light connected by thousands of small luminous dots forming a twisting three-dimensional knot, electric violet and tangerine on black, shot with a macro lens.
Top right: Heavy yellow industrial articulated robotic arm with jointed gripper in an automotive factory creating a burst of orange welding sparks, cool steel shadows.
Middle left: Small friendly white rounded domestic companion robot on a desk by a plant with black glossy faceplate and two simple glowing teal eyes, soft warm daylight, no humanoid body.
Center: Symmetrical aisle in an enormous data center, server racks either side gleaming with pinpoints of cobalt and emerald light, dramatic perspective into the center.
Middle right: Detailed artificial satellite with two cobalt solar panel wings orbiting above Earth's curving horizon, golden sunlight over blue oceans and white clouds, black space.
Bottom left: Tall white space launch vehicle lifts off between two launch towers at night on brilliant golden flames, incandescent smoke and reflections in dark water.
Bottom middle: Dark silhouette of developer viewed over the shoulder in front of two large computer monitors with out-of-focus abstract colorful horizontal lines, cobalt and orange nighttime office lighting, no legible letters.
Bottom right: A high end optical microscope with an objective turret and silver lens in brilliant turquoise laboratory light, dark blue bokeh, modern science lab research.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

### [Город, погода и учёба](../miniapp/src/assets/news-world.webp)

```text
Top left: Golden summer sunshine bursts between apartment buildings along a leafy green metropolitan avenue. Strong heat shimmer, saturated turquoise sky, glowing yellow rays.
Top middle: Brilliant forked white lightning descends through a huge storm cloud in violet sky above distant dark slate city skyline, raining heavily.
Top right: Cozy big city street in heavy snowfall at dusk, one glowing amber streetlamp in sharp focus with beautiful large flakes, white snow on trees, cobalt background with warm yellow windows.
Middle left: Evergreen Christmas tree branches with a single big red glass bauble in luminous soft warm golden festive fairy lights, incredible shallow depth of field, deep green shadows.
Center: Spectacular colorful coral and gold fireworks exploding in the night above a city at a river, reflections in dark water.
Middle right: Sun-drenched neoclassical university campus building with grand columns and broad steps in early fall, adult students seen from behind with backpacks, green and honey hues.
Bottom left: A stack of hardcover books and an open textbook at a library study desk in front of bookshelves, green vintage reading lamp, honey-colored sunlight, no titles or writing visible.
Bottom middle: A modern university auditorium from behind seated adult students looking down at a distant softly blurred lecturer on a bright stage, blue light, notebook and pen in focus in foreground.
Bottom right: Modern city skyline with dramatic glass skyscrapers at blue hour and orange fading sun, curving golden traffic light trails along a river in the foreground, wide cityscape.
This one technical asset must be an exact equal 3-row 3-column grid, square, high resolution. No typography or frame anywhere.
```

## Первые два набора с полными промптами

### [news-covers.webp](../miniapp/src/assets/news-covers.webp)

```text
One production photographic sprite atlas for a Russian news prediction app, ultra high quality SQUARE full bleed image divided PRECISELY into 3 equal columns and 3 equal rows. Nine different square, cinematic, editorial SPORTS & CULTURE stills, no white space and no dividing lines, no captions or typography. Each panel is one striking independent premium, tactile, film-grain photograph. Each has a clearly recognizable subject centered horizontally at about 38 percent from its top, darker bottom third for future overlaid type. No type in image, no frames, no logos or brands, no identifiable faces. Big bold high contrast forms. Each square has a different pure and saturated color palette.
Top row left: incredibly atmospheric pop concert seen from behind a single singer in black silhouette standing on a stage with arms raised, brilliant coral-red orange flare through smoke, sparkling crowd lights, vast audience, bright amber rim.
Top row middle: a slightly worn black and white football suspended mid-air huge, over emerald grass, packed football stadium behind lit by floodlights at night, deep green teal.
Top row right: dramatic close up of modern generic retro-futuristic game controller in three-quarter view against electric indigo and violet pink light, dual sticks, white shell, tangible.
Middle row left: brilliant film projector beams in smoky cinema above empty scarlet velvet theatre seats. Amber warm golden diagonal rays of light. No screen content.
Middle row middle: powerful white space rocket with boosters blasting vertically through dramatic clouds at sunrise, wide rich blue sky, white and peach billowing flame.
Middle row right: an open laptop with iridescent blue/cyan microchip and circuit board seen up close in foreground, futuristic cool cyan tech editorial macro photography, no text.
Bottom row left: vintage analog black vinyl disc with blank tangerine label fills the scene at a tilt on a very orange turntable. Sharp silver stylus.
Bottom row middle: beautiful monumental classic university tower and campus trees in early autumn, golden sunset through leaves, pastel mauve sky.
Bottom row right: snowfall over a big city skyline in the blue hour, warm blurred golden lights and snowflakes, luminous wintry atmosphere.
This is one technical 3x3 grid asset with exactly aligned seams at thirds horizontally and vertically. No margins. High res square.
```

### [news-events.webp](../miniapp/src/assets/news-events.webp)

```text
One production photographic sprite atlas for a Russian news prediction app, ultra high quality SQUARE full bleed image divided PRECISELY into 3 equal columns and 3 equal rows. Nine different square, cinematic, editorial SPORTS & CULTURE stills, no white space and no dividing lines, no captions or typography. Each panel is one striking independent premium, tactile, film-grain photograph. Each has a clearly recognizable subject centered horizontally at about 38 percent from its top, darker bottom third for future overlaid type. No type in image, no frames, no logos or brands, no identifiable faces. Big bold high contrast forms. Each square has a different pure and saturated color palette.
Top row left: Black ice hockey puck sliding across frosty ice with ice spray in sharp focus and black hockey stick hitting it. Powerful cold cyan white spotlights on an indoor stadium, deep navy in the distance.
Top row middle: A bright fluorescent yellow tennis ball floating just above a red-orange clay tennis court, fine cloud of clay dust in the air. Warm hard shadows in sunshine, diagonal white sideline. Sharp cinematic still.
Top row right: One premium bright gold trophy with handles in the middle of a dark arena, celebratory lights and glowing confetti, dark violet atmospheric photograph.
Middle row left: Professional esports gamer in silhouette from behind sitting in a black chair, headphones on, at a desk with screens, very vibrant blue and magenta neon lighting at an arena.
Middle row middle: A close-up of shiny futuristic humanoid robot head looking to the side made from sleek silver and dark grey metal on luminous mint green background, editorial technology story.
Middle row right: A hand holding one glowing modern smartphone, huge vibrant colorful social media notifications floating over the phone in the air as glossy little red heart and blue thumbs up bubbles; teal background. No text.
Bottom row left: A television professional studio camera pointed at a live TV stage show, inky blue shadows and warm golden light rays.
Bottom row middle: Classic orange basketball in the air going into an orange hoop on the right, dark blurred crowd in background in indoor stadium.
Bottom row right: Lively city street at dusk in rain, golden and red bokeh city lights reflecting on wet asphalt, tram blurred in the distance, indigo sky.
This is one technical 3x3 grid asset with exactly aligned seams at thirds horizontally and vertically. No margins. High res square.
```
