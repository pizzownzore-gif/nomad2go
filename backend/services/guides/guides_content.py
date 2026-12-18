# Survival quick guides, distilled from public-domain US government
# sources (noted per guide). Short, checklist-first, phone-readable.
# Each guide: id, title, icon, source, body (HTML fragment).

GUIDES = [
{
 "id": "first-aid",
 "title": "First Aid Basics",
 "icon": "⛑️",
 "source": "FM 21-11 First Aid for Soldiers; MCRP 3-02G First Aid (US gov, public domain)",
 "body": """
<p><b>First: check the scene is safe. Call emergency services if you can.</b>
Then work in this order — bleeding kills fastest.</p>
<h3>Severe bleeding</h3>
<ul>
<li>Press hard directly on the wound with cloth or your hand. Don't peek.</li>
<li>If blood soaks through, add more cloth on top, keep pressing.</li>
<li>Limb bleeding that won't stop: tourniquet 2–3 inches above the wound
(not over a joint), tighten until bleeding stops. Note the time.</li>
<li>Keep the person warm and still. Treat for shock: lay flat, legs
raised if no leg/spine injury suspected.</li>
</ul>
<h3>Not breathing / no pulse</h3>
<ul>
<li>Start CPR: push hard and fast in the center of the chest,
100–120 pushes per minute, about 2 inches deep on an adult.</li>
<li>Use an AED as soon as one arrives — turn it on and follow its voice.</li>
</ul>
<h3>Choking (adult, can't speak or cough)</h3>
<ul>
<li>5 back blows between the shoulder blades, then 5 abdominal thrusts
(fist above the navel, pull in and up). Alternate until clear.</li>
</ul>
<h3>Burns</h3>
<ul>
<li>Cool with clean running water 10–20 minutes. No ice, no butter.</li>
<li>Cover loosely with clean cloth. Don't break blisters.</li>
<li>Large, deep, or face/hands/genitals burns = emergency care.</li>
</ul>
<h3>Fractures &amp; sprains</h3>
<ul>
<li>Don't straighten it. Splint in the position found, pad it, tie
above and below the injury. Check fingers/toes stay warm and pink.</li>
<li>Cold pack + elevation for sprains.</li>
</ul>
<h3>Heat stroke (hot, confused, stopped sweating)</h3>
<ul>
<li>Cool fast: shade, loosen clothing, wet the whole body and fan.
This is life-threatening — emergency care.</li>
</ul>
<h3>Hypothermia (shivering stops, confusion, slurred speech)</h3>
<ul>
<li>Dry clothes, blankets, warm (not hot) drinks if fully awake.
Handle gently; warm the core first.</li>
</ul>
""",
},
{
 "id": "water",
 "title": "Making Water Safe to Drink",
 "icon": "💧",
 "source": "Emergency Drinking Water Treatment; Drinking Water Chlorination; FM 21-76 (US gov, public domain)",
 "body": """
<p><b>Rule: clear ≠ safe.</b> Treat all surface water.</p>
<h3>Best order of methods</h3>
<ol>
<li><b>Boil</b> — rolling boil 1 minute (3 minutes above ~6,500 ft).
Kills germs; doesn't remove chemicals or dirt.</li>
<li><b>Filter</b> — a real water filter (hollow-fiber/ceramic) removes
bacteria and protozoa. Most don't remove viruses.</li>
<li><b>Chlorine bleach</b> — plain unscented household bleach (5–6%
sodium hypochlorite): <b>8 drops per gallon</b> of clear water
(16 drops if cloudy), stir, wait 30 minutes. Should smell faintly
of chlorine; if not, repeat once and wait 15 more minutes.</li>
<li><b>Purification tablets</b> — follow the package.</li>
</ol>
<h3>Before treating</h3>
<ul>
<li>Let muddy water settle, pour through cloth to remove sediment.</li>
<li>Avoid water near fuel, chemicals, dead animals, or farm runoff —
boiling and bleach do <b>not</b> make chemical contamination safe.</li>
</ul>
<h3>How much</h3>
<ul>
<li>Plan <b>1 gallon per person per day</b> (drinking + minimal
cooking/hygiene). Hot weather or hard work: double it.</li>
<li>Store in clean, sealed, food-grade containers; label with date.
Rotate stored tap water every 6 months.</li>
</ul>
""",
},
{
 "id": "72-hours",
 "title": "First 72 Hours — Emergency Checklist",
 "icon": "🎒",
 "source": "Emergency Preparedness Checklist; Your Family Plan; FEMA civil preparedness material (US gov, public domain)",
 "body": """
<h3>Before anything happens</h3>
<ul>
<li>☐ Water: 1 gal/person/day × 3 days minimum</li>
<li>☐ Food: 3 days shelf-stable, no cooking required</li>
<li>☐ Flashlight + batteries, battery/hand-crank weather radio</li>
<li>☐ First aid kit, essential medications (7-day supply)</li>
<li>☐ Phone charger + power bank; cash in small bills</li>
<li>☐ Copies of IDs/insurance in a waterproof bag</li>
<li>☐ Family plan: meeting place, out-of-area contact, who grabs what</li>
<li>☐ Pet food, leash, carrier</li>
</ul>
<h3>When it hits</h3>
<ol>
<li><b>Safety first</b> — get out of immediate danger; check for injuries.</li>
<li><b>Information</b> — weather radio / official alerts. Don't trust rumors.</li>
<li><b>Utilities</b> — know where water/gas/electric shutoffs are; only
shut off gas if you smell it or suspect a leak.</li>
<li><b>Water</b> — fill tubs/containers early if supply may fail.</li>
<li><b>Food</b> — eat perishables first; fridge stays cold ~4 hrs
unopened, full freezer ~48 hrs.</li>
<li><b>Heat/cold</b> — one room, layer up, never run generators/grills
indoors (carbon monoxide kills silently).</li>
<li><b>Check on neighbors</b>, especially elderly or alone.</li>
<li><b>Document damage</b> with photos before cleanup.</li>
</ol>
<h3>Go-bag (grab-and-leave)</h3>
<p>Water, food bars, flashlight, radio, first aid, meds, charger, cash,
documents, change of clothes, whistle, multi-tool — one per person,
by the door.</p>
""",
},
{
 "id": "fire",
 "title": "Fire Starting",
 "icon": "🔥",
 "source": "FM 21-76 Survival; How to Build an Outdoor Fire (US gov, public domain)",
 "body": """
<p>Fire = warmth, water purification, cooking, signaling. Build it
right and it lights the first time.</p>
<h3>Prepare before you strike anything</h3>
<ul>
<li><b>Site:</b> clear ground to bare dirt, away from dry brush and
overhanging branches. Ring with rocks if available. Keep water or
dirt nearby to put it out.</li>
<li><b>Tinder</b> (catches spark/flame): dry grass, bark shavings,
cotton ball with petroleum jelly, dryer lint, fatwood shavings.</li>
<li><b>Kindling</b> (pencil-thin to finger-thick dry sticks) — a big
handful, ready to go.</li>
<li><b>Fuel</b> (wrist-thick and up) — staged nearby, dry side up.</li>
</ul>
<h3>Build and light</h3>
<ol>
<li>Tinder nest in the center; teepee or log-cabin of kindling over it,
leaving a gap on the upwind side to light through.</li>
<li>Light the tinder, shield from wind, blow gently at the base.</li>
<li>Feed kindling gradually — small to large. Don't smother it.
Fire needs air as much as fuel.</li>
<li>Once kindling is roaring, add fuel logs teepee-style.</li>
</ol>
<h3>Wet conditions</h3>
<ul>
<li>Dead standing wood is drier than wood on the ground.</li>
<li>Split logs to reach the dry interior; shave feather sticks.</li>
<li>Bark (birch especially) burns even when damp.</li>
</ul>
<h3>Safety</h3>
<ul>
<li>Never leave a fire unattended. Drown, stir, feel for heat before
leaving — cold to the touch means out.</li>
<li>Check local burn bans; in high wind, don't light at all.</li>
</ul>
""",
},
{
 "id": "shelter",
 "title": "Shelter Basics",
 "icon": "⛺",
 "source": "FM 21-76 Survival; Wilderness Shelter Types (US gov, public domain)",
 "body": """
<p>Exposure kills faster than hunger. Shelter first, before dark,
before you're exhausted.</p>
<h3>Site selection</h3>
<ul>
<li>Dry, level ground; not in a dry creek bed or low spot that floods.</li>
<li>Out of the wind; near water and firewood, but not right on either.</li>
<li>Look up: no dead branches ("widowmakers") overhead.</li>
<li>Small shelter = warm shelter. Just big enough to lie in.</li>
</ul>
<h3>Quick shelters</h3>
<ul>
<li><b>Lean-to:</b> ridgepole between two trees/forks, poles leaned
against it, cover with tarp, branches, leaves — thick layer sheds rain.</li>
<li><b>Debris hut:</b> ridgepole on a fork, rib sticks along it,
pile 2–3 ft of leaves/debris over everything, stuff the inside with
dry leaves for insulation. Crawl in, plug the door with a debris bundle.</li>
<li><b>Tarp A-frame:</b> cord between two trees, tarp draped over,
edges staked low. Fast and dry.</li>
</ul>
<h3>Insulation rules</h3>
<ul>
<li>The ground steals more heat than the air — thick bed of dry
leaves, boughs, or a pad under you is not optional.</li>
<li>Stay dry: wet clothes + wind = hypothermia even above freezing.</li>
<li>Fire in front of a lean-to opening reflects heat in; keep it small
and controlled.</li>
</ul>
""",
},
{
 "id": "food-storage",
 "title": "Food Storage & Amounts",
 "icon": "🥫",
 "source": "Food and Water in an Emergency; How Much to Store; FEMA material (US gov, public domain)",
 "body": """
<h3>How much</h3>
<ul>
<li><b>3 days minimum</b> for emergencies; 2 weeks is a solid home goal.</li>
<li>Plan roughly <b>2,000 calories per person per day</b>; more for
heavy work, cold weather, teens.</li>
<li>Store what you actually eat — rotate through it (first in, first out).</li>
</ul>
<h3>Best staples</h3>
<ul>
<li>Rice, beans, oats, pasta — cheap, dense, keep for years dry and sealed.</li>
<li>Canned meats, vegetables, fruit, soups — no cooking needed.</li>
<li>Peanut butter, nuts, dried fruit, granola/energy bars.</li>
<li>Powdered milk, salt, sugar, cooking oil, spices (morale matters).</li>
<li>Comfort items: coffee, tea, hard candy — small weight, big lift.</li>
</ul>
<h3>Storage rules</h3>
<ul>
<li><b>Cool, dark, dry.</b> Heat is the enemy — every ~18°F cooler
roughly doubles shelf life.</li>
<li>Sealed food-grade buckets/bins keep out moisture and pests.</li>
<li>Label everything with the date. Check twice a year; eat the oldest.</li>
<li>Don't forget: can opener, pet food, baby food/formula if needed,
special-diet items.</li>
</ul>
<h3>When the power's out</h3>
<ul>
<li>Fridge ~4 hours unopened; full freezer ~48 hours (24 if half full).</li>
<li>When in doubt, throw it out — food poisoning with no hospital is
far worse than hunger.</li>
</ul>
""",
},
{
 "id": "hygiene",
 "title": "Hygiene & Sanitation",
 "icon": "🧼",
 "source": "FM 21-10 Field Hygiene and Sanitation (US gov, public domain)",
 "body": """
<p>More people die from disease after disasters than from the disaster.
Sanitation is survival.</p>
<h3>Hands</h3>
<ul>
<li>Wash with soap 20 seconds: before eating/cooking, after toilet,
after handling waste or animals.</li>
<li>No water? Hand sanitizer (≥60% alcohol), or ash/sand scrub in a pinch.</li>
</ul>
<h3>Human waste</h3>
<ul>
<li>Dig a latrine <b>at least 200 ft (about 70 paces)</b> from water,
food, and sleeping areas, downhill/downwind if possible.</li>
<li>Cat hole: 6–8 inches deep, cover completely when done.</li>
<li>Bucket toilet with a tight lid + trash-bag liners works indoors;
add kitty litter, sawdust, or ash after each use to cut odor and flies.</li>
<li>Never put waste in or near streams, wells, or gardens.</li>
</ul>
<h3>Water &amp; food areas</h3>
<ul>
<li>Keep drinking-water containers covered and dedicated — never dip
dirty hands/cups in; pour instead.</li>
<li>Dispose of garbage away from camp; burn or bury food scraps to
avoid animals and flies.</li>
<li>Wash dishes hot and soapy; air-dry in sun if possible.</li>
</ul>
<h3>Body</h3>
<ul>
<li>Keep feet dry, change socks daily — trench foot and blisters
disable people fast.</li>
<li>Cover cuts, clean them daily; watch for redness spreading.</li>
<li>Teeth: brush or chew a frayed twig; dental pain with no dentist
is miserable and dangerous.</li>
</ul>
""",
},
{
 "id": "map-compass",
 "title": "Map & Compass Basics",
 "icon": "🧭",
 "source": "Map and Compass; FM 21-76 Survival (US gov, public domain)",
 "body": """
<h3>Compass basics</h3>
<ul>
<li>Red needle points <b>magnetic north</b>. Hold flat, away from
metal and phones.</li>
<li>Bearings: 0°/360° north, 90° east, 180° south, 270° west.</li>
<li>To follow a bearing: set it on the dial, turn your body until
the needle aligns with north on the dial, walk where the
direction-of-travel arrow points. Pick a landmark, walk to it, repeat.</li>
</ul>
<h3>Declination</h3>
<ul>
<li>Map north (true) and compass north (magnetic) differ by a few
degrees depending on where you are — printed on topo maps. Over
miles, ignoring it puts you well off course.</li>
</ul>
<h3>Reading a map</h3>
<ul>
<li>Contour lines close together = steep; far apart = flat.
V-shapes point uphill (streams flow out of the V).</li>
<li>Orient the map: rotate it until map north matches compass north,
then features line up with the ground.</li>
<li>Know your scale bar — estimate distance before you walk it.
Roughly 2–3 mph on trail, 1 mph or less cross-country.</li>
</ul>
<h3>No compass?</h3>
<ul>
<li>Sun rises roughly east, sets roughly west (exact only at equinoxes).</li>
<li>At night in the northern hemisphere, the North Star (end of the
Little Dipper's handle) is within a degree of true north.</li>
<li>Shadow stick: mark a stick's shadow tip, wait 15+ minutes, mark
again — line between marks runs west→east.</li>
</ul>
<h3>If lost</h3>
<ul>
<li><b>S.T.O.P.</b> — Stop, Think, Observe, Plan. Wandering makes
search areas huge. Stay put if someone knows your route.</li>
</ul>
""",
},
{
 "id": "knots",
 "title": "Five Knots Worth Knowing",
 "icon": "🪢",
 "source": "Handbook of Knots & Splices (public domain); FM 21-76",
 "body": """
<p>Five knots cover most camp and emergency jobs. Practice until
your hands know them in the dark.</p>
<h3>1. Bowline — fixed loop that won't slip or jam</h3>
<ul>
<li>Make a small loop in the standing line. Rabbit (working end) comes
up through the hole, around the tree (standing line), back down the hole.</li>
<li>Rescue loop, tying to a post, sail work. Easy to untie after loading.</li>
</ul>
<h3>2. Figure-eight on a bight — strong loop mid-rope</h3>
<ul>
<li>Double the rope, tie a figure-eight with the doubled end.</li>
<li>Clip-in point, hauling, anchor loop.</li>
</ul>
<h3>3. Trucker's hitch — cinch a load tight</h3>
<ul>
<li>Loop in the line, working end around the anchor, back through the
loop, pull for 3:1 tension, finish with two half-hitches.</li>
<li>Tying down cargo, tensioning a tarp ridgeline.</li>
</ul>
<h3>4. Taut-line hitch — adjustable guyline</h3>
<ul>
<li>Two wraps around the standing line inside the loop, one outside;
slides to tension, grips under load.</li>
<li>Tent/tarp guylines you can adjust without retying.</li>
</ul>
<h3>5. Square (reef) knot — join two ropes</h3>
<ul>
<li>Right over left, then left over right. Lies flat.</li>
<li>Bandages, bundling, joining similar-size cord. <b>Not</b> for
climbing or life-safety loads.</li>
</ul>
<p><b>Rule:</b> if a knot matters, back it up with a stopper knot in
the tail, and test before trusting it.</p>
""",
},
{
 "id": "severe-weather",
 "title": "Severe Weather",
 "icon": "⛈️",
 "source": "FEMA civil preparedness material; NOAA/NWS safety guidance (US gov, public domain)",
 "body": """
<h3>Tornado</h3>
<ul>
<li><b>Warning = act now.</b> Lowest floor, small interior room
(bathroom/closet), away from windows. Cover head/neck.</li>
<li>No basement? Interior hallway, under sturdy furniture.</li>
<li>Mobile home or vehicle: get to a sturdy building or lie flat in
a low ditch away from the vehicle. Never shelter under an overpass.</li>
</ul>
<h3>Hurricane / flooding</h3>
<ul>
<li>Evacuate when told — water is the killer, not wind.</li>
<li><b>Turn around, don't drown:</b> 6 inches of moving water knocks
you down; 12 inches floats a car. Never drive through flooded roads.</li>
<li>After: avoid floodwater (sewage, chemicals, downed lines).</li>
</ul>
<h3>Lightning</h3>
<ul>
<li>Thunder roars, go indoors. Wait 30 minutes after last thunder.</li>
<li>No shelter: avoid lone trees, water, metal, high ground. Crouch
low, feet together, minimize ground contact.</li>
</ul>
<h3>Winter storm</h3>
<ul>
<li>Stay in, layer up, one heated room. Watch pipes (drip faucets,
open cabinets).</li>
<li>Driving: full tank, kit in car, tell someone your route.
Stranded: stay with the vehicle, run engine 10 min/hour for heat,
keep exhaust pipe clear of snow (carbon monoxide).</li>
</ul>
<h3>Extreme heat</h3>
<ul>
<li>Hydrate before you're thirsty; electrolytes if sweating heavily.</li>
<li>Never leave kids/pets in a parked car — minutes can kill.</li>
</ul>
""",
},
{
 "id": "power-outage",
 "title": "Power Outage",
 "icon": "🔌",
 "source": "FEMA civil preparedness material (US gov, public domain)",
 "body": """
<h3>First moves</h3>
<ul>
<li>Check if it's just you: breaker panel, neighbors, utility outage map.</li>
<li>Unplug sensitive electronics (surge when power returns); leave one
light on so you know when it's back.</li>
<li>Keep fridge/freezer closed — fridge ~4 hrs, full freezer ~48 hrs.</li>
</ul>
<h3>Carbon monoxide — the silent killer</h3>
<ul>
<li><b>Never</b> run generators, grills, camp stoves, or vehicles in
a garage or indoors — even with the door open.</li>
<li>Generator: outside, at least 20 ft from windows/doors, exhaust
pointing away. Battery CO alarm in the house is cheap insurance.</li>
</ul>
<h3>Light &amp; heat</h3>
<ul>
<li>Flashlights/headlamps over candles (fire risk). If candles,
never unattended, away from anything flammable.</li>
<li>Cold: one room, blankets, layer clothing, close off unused rooms.</li>
<li>Heat: shade windows, hydrate, wet cloth on neck, check on elderly.</li>
</ul>
<h3>Water &amp; food</h3>
<ul>
<li>Well pump = no water without power: store water ahead, fill tubs early.</li>
<li>Eat fridge food first, then freezer, then pantry.</li>
</ul>
<h3>Staying informed</h3>
<ul>
<li>Battery/hand-crank radio for official updates; conserve phone
battery (airplane mode between check-ins).</li>
</ul>
""",
},
{
 "id": "vehicle",
 "title": "Vehicle Emergency",
 "icon": "🚗",
 "source": "FEMA material; FM 21-76 Survival (US gov, public domain)",
 "body": """
<h3>Kit to keep in the car</h3>
<ul>
<li>Water (rotate it), food bars, blanket, flashlight, phone charger/power bank</li>
<li>Jumper cables or jump pack, tire inflator, basic tools, duct tape</li>
<li>First aid kit, reflective triangle/flares, whistle</li>
<li>Seasonal: ice scraper, sand/kitty litter, extra warm clothes</li>
</ul>
<h3>Breakdown</h3>
<ul>
<li>Get fully off the road if you can; hazards on; triangle behind you.</li>
<li>Stay with the vehicle — it's shelter and easier to find than a person.</li>
<li>Lock doors; crack a window; be cautious with strangers offering rides.</li>
</ul>
<h3>Stranded in snow/cold</h3>
<ul>
<li>Run engine ~10 minutes per hour for heat; <b>clear snow from the
exhaust pipe first</b> (carbon monoxide).</li>
<li>Tie a bright cloth to the antenna; dome light on at night when
engine runs. Stamp SOS in snow if it may be seen from air.</li>
<li>Move fingers/toes, huddle for warmth; don't eat snow (lowers core
temp — melt it first).</li>
</ul>
<h3>Stranded in heat</h3>
<ul>
<li>Shade, ration sweat not water — drink when thirsty, rest in
the coolest hours, signal with mirrors/horn.</li>
</ul>
<h3>Before trips</h3>
<ul>
<li>Tell someone your route and ETA. Full tank in remote areas.
Check tires (including spare), fluids, weather along the route.</li>
</ul>
""",
},
{
 "id": "signaling",
 "title": "Signaling for Rescue",
 "icon": "🆘",
 "source": "FM 21-76 Survival (US gov, public domain)",
 "body": """
<p>Rescuers can't help who they can't find. Signal big, signal in
threes, keep signaling.</p>
<h3>Universal distress</h3>
<ul>
<li><b>Three of anything</b> = distress: three whistle blasts, three
fires in a triangle, three flashes, three piles of rocks.</li>
<li>Whistle carries far farther than shouting and doesn't wear out.</li>
</ul>
<h3>Ground-to-air signals</h3>
<ul>
<li>Make letters <b>at least 10 ft tall</b> with rocks, logs, or
trampled snow: <b>SOS</b> or <b>X</b> (need help), <b>V</b> (need
assistance), <b>→</b> direction you went.</li>
<li>Contrast is everything: dark material on snow/sand, light on dark ground.</li>
<li>Smoke by day (green vegetation on fire = white smoke), flame by night.</li>
</ul>
<h3>Light &amp; mirror</h3>
<ul>
<li>Signal mirror flashes can be seen for miles on a sunny day —
aim the flash at aircraft/ships, sweep slowly.</li>
<li>At night: flashlight strobe or three flashes, repeat.</li>
</ul>
<h3>Help rescuers help you</h3>
<ul>
<li>Stay put if your route was known — search starts from last known point.</li>
<li>Bright clothing/gear spread out where it can be seen from above.</li>
<li>Conserve phone battery; text (uses less power, may get through
when calls won't); move to high ground for signal.</li>
</ul>
""",
},
{
 "id": "self-defense",
 "title": "Self-Defense: Awareness & Avoidance",
 "icon": "🛡️",
 "source": "FEMA/community safety material; general personal-safety guidance (public domain)",
 "body": """
<p>The best fight is the one that never happens. Awareness,
avoidance, de-escalation, and escape keep more people safe than
any technique.</p>
<h3>Awareness</h3>
<ul>
<li>Head up, phone down in parking lots and transit. Know your exits.</li>
<li>Trust unease: if a person or place feels wrong, leave — politeness
is not worth safety.</li>
<li>Vary routines when tensions are high; tell someone where you'll be.</li>
</ul>
<h3>Avoidance</h3>
<ul>
<li>Well-lit, populated routes; walk with others when you can.</li>
<li>Keys ready before you reach the car; lock doors as soon as you're in.</li>
<li>Don't advertise: supplies, cash, and valuables stay out of sight.
In a disaster, being known as "the house with everything" is a risk.</li>
</ul>
<h3>De-escalation</h3>
<ul>
<li>Calm voice, open hands visible, give space. Don't match aggression.</li>
<li>Property is replaceable — hand over wallet/goods rather than
resist over things.</li>
<li>Create distance and barriers (car, counter, fence) while you talk.</li>
</ul>
<h3>Home security</h3>
<ul>
<li>Solid doors, deadbolts, reinforced strike plates; lock windows.</li>
<li>Exterior lighting (motion lights), trimmed shrubs near entries.</li>
<li>Know your neighbors; watch each other's places.</li>
<li>Family plan: safe room, how to call for help, where to meet outside.</li>
</ul>
<h3>If escape is possible — escape</h3>
<ul>
<li>Run toward people, light, and help. Yell "Fire!" or "Call 911!" —
specific shouts get action.</li>
<li>Drop belongings to run faster. Don't stop until you're safe,
then call emergency services and report.</li>
</ul>
""",
},
{
 "id": "family-plan",
 "title": "Family Emergency Plan",
 "icon": "👨‍👩‍👧",
 "source": "Your Family Plan; FEMA civil preparedness material (US gov, public domain)",
 "body": """
<p>Decide now, while calm, what you'll do under stress. Write it
down; everyone gets a copy.</p>
<h3>Contacts</h3>
<ul>
<li>☐ Out-of-area contact everyone can call/text (local lines jam first)</li>
<li>☐ Emergency numbers, doctor, vet, utility companies — on paper,
not just in phones</li>
<li>☐ School/work pickup authorizations and plans</li>
</ul>
<h3>Meeting places</h3>
<ul>
<li>☐ Just outside the home (fire)</li>
<li>☐ Outside the neighborhood (can't get home)</li>
<li>☐ Out of town (evacuation) — with address and route options</li>
</ul>
<h3>Roles &amp; grab list</h3>
<ul>
<li>☐ Who grabs kids, pets, go-bags, documents, medications</li>
<li>☐ Where shutoffs are (water, gas, electric) and how to use them</li>
<li>☐ Vehicle fuel kept above half tank as a habit</li>
</ul>
<h3>Special needs</h3>
<ul>
<li>☐ Medications, medical equipment + backup power plan</li>
<li>☐ Infants, elderly, disabled family members — specific plans, not assumptions</li>
<li>☐ Pets: carriers, food, vet records, pet-friendly shelter options</li>
</ul>
<h3>Practice</h3>
<ul>
<li>☐ Walk the plan twice a year; kids should know it cold</li>
<li>☐ Test: can everyone reach the out-of-area contact from memory?</li>
<li>☐ Update the plan when people, jobs, or addresses change</li>
</ul>
""",
},
]
