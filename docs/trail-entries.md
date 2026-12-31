# Trail entries: fields, parking and how they show in the app

The `NEARBY_TRAILS` list in `public/index.html`. For one trail's entry, line, history and open questions together, run `python3 -I tools/trails.py notes ID`.

## An entry

```js
{
  id: 'n1',
  name: 'Minuteman Bikeway',
  state: 'MA',
  miles: 10,          // off-road trail only
  distMi: 8,          // straight-line miles from Concord to lat/lng
  surface: 'Paved',
  lat: 42.378,        // middle of the trail's line
  lng: -71.228,
  url: 'https://...', // info page
  desc: 'One-line description',
  osmNames: ['Alias 1'],   // optional, for OSM name matching (see map-lines.md)
  parking: [               // optional, 2-4 real lots, roughly start/middle/end
    { name: 'Lot name, street, town', lat: 42.xxx, lng: -71.xxx },
  ]
}
```

- **Ids** aren't in order or continuous (`n19` was a duplicate and is retired). Find the next with `grep -oE "id:'n[0-9]+'" public/index.html | grep -oE '[0-9]+' | sort -n | tail -1`, add 1, and check afterwards that `... | uniq -d` is empty. A reused id overwrites another trail's line.
- **Order in the array doesn't matter**: `renderNearby()` sorts by `distMi`.
- **`lat`/`lng`** matter only for a trail with no line, for `distMi`, and for ties between OSM names. Ride matching uses the line. Exception: `n76`'s point sits between its two sections.
- **`url`**: popups say "TrailLink ↗" only for traillink.com, otherwise "Trail info ↗" (`trailLinkLabel()`).
- **`parkingCandidates`** (optional, not shown): a longer list of lots to choose from, as on `n05`.

## What belongs in the list

Rail history doesn't matter: any car-free, paved or gravel path that suits a hybrid bike. At least 2.5 mi for rail trails and 5 mi for others. `distMi` up to 100 is the main area; 100 to 250 mi (VT, NY, ME, NJ, PA) is the extended range.

Exceptions the user made: `n96` Whitney Spur (2 mi), `n110` Battle Road (4.9 mi, near home), `n111` Yankee Doodle (4 mi, under construction), `n122` Sandwich (4 mi). Excluded as mountain-bike terrain: Middlesex Fells.

The Mass Central Rail Trail is several entries, `n98`–`n105`, because it is many separate built sections. The Norwottuck part is `n49`.

## Parking

- Real lots only, from official trail, town or state sites or mapped in OSM, never guessed. Check each pin's distance to the line. If an address search lands in the wrong place, use a more exact search.
- Without parking: `n06` (not open yet), `n09` (no lot found), `n111` (under construction). Lots still to confirm are in the watchlist.
- Each lot is an Apple Maps directions link (`appleMapsUrl()`), labelled with its real name. Cards use small buttons (`parkingLinksHtml()`), popups use full-width rows (`parkingRowsHtml()`) so long addresses fit.
- Pins on the map stay hidden until that trail is clicked on the map or in its card (`revealParkingForTrail()`), then stay until the page is reloaded. `focusNearby()` calls it directly too, because a ridden trail's card opens the ride instead of the trail popup.

## The Nearby tab

- Filters: surface, "On Map" and "Unridden" combine freely. They sit behind the "Filters" button (`toggleFiltersExpanded()`).
- **"On Map"** (`nearbyOnMapOnly`, on by default) shows trails with any point of their line inside the map view, and updates as the map moves. Only trails with no line use their single point. Checking the point alone was a bug: it hid trails that were in view.
- With "On Map" on, the list sorts by distance from the rider (one location fix, `requestUserLocationForSort()`) and leaves out the "Extended Range" divider. If location is refused, it stays unsorted.
- iPhone and iPad open on Nearby, other devices on My Rides (`isIOS()`, which also catches iPads that report as Macs).
- **"📋 Investigate"** (desktop only, on cards and popups) copies a prompt for researching that trail's line. It shows for every trail, since a trail can have a line that is broken into pieces.

## Map display

- **Three colours only**: green `#2d7a3a` for the ride's own track (`addRiddenToMap()`), dark blue `#2563b0` for trail (`NEARBY_LINE_COLOR`), light blue `#8fb8e8` for on-road parts (`NEARBY_ROAD_LINE_COLOR`). Every line is drawn at full strength, ridden or not: dimming ridden trails looked like a fourth colour and hid which part had been ridden.
- **Tiles** are CARTO Voyager, chosen because it shows street names without highway shields. The "Leaflet" credit is hidden; the OpenStreetMap and CARTO credits must stay.
- **CARTO key**: tiles show a watermark without a free key (carto.com/basemaps/apikey, 5M tiles a month). It works from any address. `server.js` puts `CARTO_API_KEY` from each machine's `.env` into the `__CARTO_API_KEY__` placeholders when it serves the page. The development route reads the page fresh each time, so it does its own replacement. Never build the key into the image or commit it.
- **Tapping thin lines**: both maps use `L.canvas({ tolerance: 15 })`, which widens the tap area by 15 px without changing how anything looks. Leaflet's default SVG drawing has no such setting.
