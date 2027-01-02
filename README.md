# onlyworlds (Python)

OnlyWorlds is an open standard for worldbuilding data: 22 element types (characters, locations, events, laws and the rest) that any tool can read and write. This is a Python client for its API, and a reader and writer for OnlyWorlds world folders (a world as a folder of JSON files). Python 3.12+, no runtime dependencies (the optional OKF export needs PyYAML).

## Install

```bash
pip install onlyworlds
```

The newest unreleased code: `pip install git+https://github.com/OnlyWorlds/python-sdk`.

## First run

Moppetopia is a public demo world. Its read-only key, `0000000001`, needs no account:

```python
from onlyworlds import Client

client = Client("0000000001")
print(client.get_world()["name"])
for c in client.list_page("character", filter={"name__icontains": "fluffington"})["data"]:
    print(" ", c["name"])
```

```
Moppetopia
  Admiral Fluffington
```

A world its owner has opened to anyone reads with no key at all: name it with `world=` (since 0.180.0). Such a client reads elements, search, backlinks, the world and a Character's draught, and refuses every other call before sending it:

```python
from onlyworlds import Client

moppetopia = Client(world="0695db52-5433-7332-8000-db7fe10da375")  # no key: what the public reads
print(moppetopia.get_world()["name"])
```

## Your own world

Create a world at [onlyworlds.com](https://www.onlyworlds.com); its keys are on its world page. A new key is shown once, so copy it then.

- An `ow_r_` key reads, with no PIN: `Client("ow_r_…")`. One you make reads your whole world, the elements you hid and members' messages and usernames included, so keep it out of anything you hand on.
- An `ow_w_` key reads and writes. Writes also send a PIN: `Client("ow_w_…", "…")`.
- For code that writes, give it its own [AI seat](https://docs.onlyworlds.com/docs/development/agents), a key for one tool or script. The seat's key and its `ow_s_` secret (passed as the PIN) work in one world, and you can remove them without touching your account PIN.

Elements are plain dicts:

```python
writer = Client("ow_w_…", "ow_s_…")
peak = writer.create("location", {"name": "Dragon Peak"})
writer.patch("location", peak["id"], {"supertype": "Mountain"})

for character in client.iter_elements("character", expand=["species"]):
    print(character["name"])
```

`client.search("APP-142", limit=200)` finds the elements whose name or text holds every word you give, as whole words. A word is a run of letters, digits or underscores, so `APP-142` is two words, and each result carries only a `snippet` of one field: read an element before relying on a key it must hold whole. There are no pages: `truncated` means more matched than `limit` (at most 200) let through.

An element can be created hidden from its first moment: `writer.create("narrative", {"name": "The plot", "hidden": True})`, and the same on `upsert` (a PUT whose id is new) and each `bulk` item. Only the owner's keys and a co-builder's may; any other key gets `ApiError` 403 `hidden_not_allowed` (`err.is_hidden_not_allowed`), and nothing is created. On an update the mark is never sent: `patch` leaves it out, a PUT that replaces ignores it, and an existing element is hidden or shown through its own route on the site.

## Any export, in one call

`onlyworlds.bring` takes a file's bytes, tells which app made it (Kanka, World Anvil, LegendKeeper, Campfire, Notion, CartoVox or SillyTavern) and gives one `.owworld` with every file as that app's own importer below writes it. No request, nothing left on the disk; it runs in a browser too, with Pyodide.

```python
from pathlib import Path

from onlyworlds.bring import CannotBring, bring

try:
    brought = bring(Path("export.zip").read_bytes(), "export.zip")
except CannotBring as e:
    print(e.reason, e.app, e.choose)  # other_format legendkeeper lk: their Markdown export, choose LK instead
else:
    Path(brought.file_name).write_bytes(brought.world_file)
    print(brought.report["counts"], brought.report["hidden"], "hidden")
```

Before such a world goes online, two keys of the report are worth a look. `instructions` says which elements hold a text that its app keeps out of sight, such as a character card's system prompt, and where each one stands: whoever can read the world can read it. `pictures_in_file` says how many elements show a picture that lies in the file and so stays behind, and whose picture is missing.

## World folders

A world folder is one JSON file per element, in [the world folder format](https://docs.onlyworlds.com/docs/schema/folders). [Atlas](https://atlas.onlyworlds.com), the OnlyWorlds editor, reads and writes the same format.

```python
from onlyworlds import export_world, read_folder

export_world("moppetopia", api_key="0000000001")
folder = read_folder("moppetopia")
assert folder.world is not None  # None when world.json is missing or unreadable: see .skipped and .gone
print(folder.world["name"], len(folder.elements), "elements")
```

An exported folder's `world.json` says where it came from and which part of the world it holds: `source` names the server, the world's id and when it was exported, and `exported_as` says whether the key read the whole world as its owner, as a member (with its role), or as one Character (a guest's slice). When the server can't say which (`GET /me` refused or missing), `exported_as` is left out rather than guessed. `producer` says which tool made the folder and from what: `{"tool": "onlyworlds", "version": "<this package's version>", "input": "server"}`. A folder written from another folder (a branch, a copy) keeps its maker's `producer` as it found it, and one with none gets none.

`write_folder(root, world, elements)` writes a folder from a world dict and a dict of element lists by type, keeping every key the world dict has. A world's JSON download is those two things under `world` and `elements`: load it and hand both over. A group under a key that is not an element type is left out whole, the rest is written, and a `UserWarning` and the report's `left_out` name it. Reading never changes a file, and a file without an id is skipped and left alone. A download saved as a folder's `world.json` is not read as a world: `folder.world` is `None`, and `folder.skipped` says what the file is and how to make a folder of it. A link inside the folder (a symbolic link, or a junction or mount point on Windows) is not followed: where one stands for `world.json`, `elements/`, `spatial/`, a type folder or an element's file, `folder.skipped` names it, with a reason that begins `a link:`. The path you give may itself be a link.

A whole world also travels as one file, an `.owworld` (a zip by another name, the folder format's §4.7):

```python
from onlyworlds import read_world_file, write_world_file

write_world_file("moppetopia", "moppetopia.owworld")
world = read_world_file("moppetopia.owworld")
world.to_folder("moppetopia-copy")
```

`write_world_file` carries `world.json` byte for byte (its `producer`, `source` and `format_version` included; only a visitor's `came_in` is left out, as in the elements) and the folder's parts, `elements/`, `spatial/`, `media/` and `records/`, and nothing else: never an `api` block, never a tool's own folder unless you hand it in (`private_dir=".atlas"`, which makes the file a private copy rather than one to send around), and never a producer's records its `records/RECORDS.json` entry marks `"private": true` unless you ask (`include_private_records=True`); the manifest itself always travels as it is. When that list can't be read, or is called `records.json`, nobody can tell what is private, so no file is written: mend or rename it, or ask for the private records too. A hidden element (`hidden: true` in its file) travels byte for byte, since the file is a copy; for a file you hand to someone else, `include_hidden=False` leaves every hidden element's file out whole, and a list passed as `hidden_left_out=` receives their paths. Nothing else changes, so a link from a visible element to a hidden one keeps an id the file no longer holds. An element's author fields (`created_by`, `changed_by`, `changed_via`, `changed_client`, `doors` and `came_in`) record which member and which tool wrote it and by which way it came in, which means nothing to someone the world is handed to, so every element file leaves them out by default (`created_at` and `updated_at` stay): a file holding any of them is rewritten without them in the folder's own form, and a file holding none travels byte for byte. So does a file that can't be read as one JSON object, or that holds a whole number no double holds exactly (the first is 9007199254740993), with whatever is in it. To archive your own world as it is on disk, pass `include_author_fields=True`. A share carries a file under `elements/` or the old `spatial/` only when the package's folder reader (`read_folder`) serves it as an element and it holds no mark. Every other file there is left out as well, and a second list, `unread_left_out=`, receives those paths: a file that is not UTF-8 JSON (a write cut short, or text after the one JSON value), is nested more than 200 deep, holds a number that is not finite, is not an object or has no `id`; a file with another extension, deeper than a type folder (a hidden element's file moved into `old/` by hand) or in a folder that is no type. Where several files hold one id, the one `read_folder` serves travels and the others are left out and listed there too; as soon as one of them is hidden none travels, since which mark is the element's cannot be said. Of the files under `media/` a share carries only those that something in it names: an element, or `world.json`, with the file's path in one of its texts (`media/gate.png`, as written or percent-encoded), or a Map, whose `image_media_id` leads to the note `<that id>.meta.json` and the picture beside it. So a picture that only a hidden element shows stays out, and so does one nobody names; a third list, `media_left_out=`, receives their paths. A tool's dot-folder never goes into a share, not even the one you name in `private_dir=`, since a tool can keep whole copies of hidden elements there; a fourth list, `tool_files_left_out=`, receives its files' paths. A copy carries every such file byte for byte and never rewrites it. The same folder gives the same bytes on one Python. `read_world_file` checks the whole archive before it unpacks anything and refuses a file it cannot open safely with a `WorldFileError`, whose `reason` names one of the spec's twelve causes (`unsafe_path`, `collision`, `too_big`, ...). It gives the same verdict as the TypeScript and Unity SDKs on every case of the format's conformance set.

To send a folder's edits back, keep a copy exported before you edited, then push the difference:

```python
from onlyworlds import push

result = push("moppetopia-before", "moppetopia", api_key="ow_w_…", pin="ow_s_…", log_path="push.jsonl")
```

`push` sends only the fields that changed, retries what the server asks it to retry, checks that what came back is what it sent, and logs every write, so running it again skips what already landed. `dry_run=True` shows the plan without sending it. `push` patches elements that are in both folders; it creates and deletes nothing. It never sends the hidden mark: an element you marked `hidden: true` in the folder but not in the copy from before is already on the server, visible, so `push` sends nothing for it (`result.hidden`) until you hide it there; a new element goes through `create`, `upsert` or `bulk`, which carry the mark. Where the folder's element lost the room mark (`x_room_of`) the copy from before holds, `push` leaves the mark on and says so in `result.notes`; to take it off, set the key to `null` or `""`.

A copy served to a member who does not see all of the world may carry `left_out_seal`, an opaque string sealing up to eight of the link ids that copy left out of the element (which eight is the platform's); a write that sends it back keeps those ids, and any others left out are as before. `push` never counts the seal as a change, and each patch carries the seal from the copy exported before you edited (the values came from that read), never the folder's. So after a push, export a fresh copy before the next round of edits: the old copy, used again for a second push, can carry a seal older than the world.

An `image_url` may be the path of a file in the folder (`media/mara.png`) instead of a web address. Such a path is never sent and never clears the picture the element has online; `result.pictures_kept_home` lists those elements. To show the picture online, upload the file and write the address you get.

The world's `origin` is a world's birth line, written once: a push sets it only on a first fill from a folder made elsewhere, never from a folder exported from the same world, and never over a first import. When `get_world()` serves `origin` null in both keys and the folder's `source.world` is not that world (or the folder has no `source` line, as a converter's first output), `push` sends the folder's `source` and `producer` from `world.json` in one `PATCH /world` and reports it in `result.origin`. `patch_world` sends the two only when you name them (`source=`, `producer=`; `None` clears one); a folder `world.json` handed to it keeps its own pair home, since that pair names the folder's maker.

A world kept in [Notion](https://www.notion.com/) becomes a folder without retyping it. Export the workspace or page from Notion as "Markdown & CSV", then:

```bash
python -m onlyworlds.notion Export.zip my-world --plan   # what would become what; writes nothing
python -m onlyworlds.notion Export.zip my-world
```

```python
from onlyworlds.notion import import_notion

report = import_notion("Export.zip", "my-world")
print(report.render())
```

A database whose title is one of the 22 types (`Characters`, `Locations`, any case, singular or plural), or that has a `Type` column naming one per row, becomes elements of that type. A column becomes a field when its name matches the field's (`Birth Date` is `birth_date`), and a relation column becomes a link when it matches a link field and its pages are in the export. Every other page becomes a Narrative, and so does each row of a database whose type the door cannot tell (supertype `Article`, the database's name as subtype). Nothing is dropped: a column that doesn't fit is kept as `x_notion_<column>`, and attachments a page links to are copied into `media/notion/`. Ids come from Notion's page ids, so importing the same export twice gives the same folder. The run ends with a report naming every column it could not place and every link it could not resolve, so you can see what to rename in Notion before the next export. No AI, no account. It has read two real exports of one small workspace, one with folders for sub-pages and one flat (the door's test fixtures); a third layout, folders named by title and id, is built from Notion's documented shape and not yet seen in a real export.

A world kept in [LegendKeeper](https://www.legendkeeper.com/) becomes a folder from LegendKeeper's own export file (Project Settings, Export; the `.lk` file or the JSON one), with no key and no account:

```bash
python -m onlyworlds.legendkeeper --file my-world.lk my-world --plan   # what would become what; writes nothing
python -m onlyworlds.legendkeeper --file my-world.lk --map faction=Institution my-world
python -m onlyworlds.legendkeeper --file my-world.lk --import-map my-world   # also type LegendKeeper's common tags (city, organization, ...)
```

or through LegendKeeper's own API, read-only, with your project's API key (Project Settings, Developers, API Keys) and the project's id:

```bash
export LEGENDKEEPER_API_KEY=lk_...                                          # or --key-file PATH
python -m onlyworlds.legendkeeper --project ID my-world --plan
python -m onlyworlds.legendkeeper --project ID --map faction=Institution my-world
```

```python
from onlyworlds.legendkeeper import ApiSource, import_legendkeeper

report = import_legendkeeper("my-world.lk", out_dir="my-world")  # the export file
report = import_legendkeeper(ApiSource(key), "ID", "my-world", type_map={"faction": "institution"})
print(report.render())
```

A project written by an OnlyWorlds push (each element's id in an `onlyworlds-id` row, its supertype and subtype as `ow-supertype:` and `ow-subtype:` tags) comes back as the same elements: the id is the one the row names, the tags fill the two fields, and extension keys return under their own names. Both roads give the same elements. The export file names no project, so its ids are keyed on the project's first top-level page; pass `--project ID` with `--file` to key them on the project's own id, the same ids the API road gives. LegendKeeper's Markdown export is not read: it loses the tags, the properties and the hidden marks.

LegendKeeper has no element types, so a page's type comes from its tags: a tag that is one of the 22 type names (`character`, `Location`) types it, `--map TAG=TYPE` adds your own tags, and every other page becomes a Narrative (supertype `Article`). The report also offers the shared import map, LegendKeeper's common tags to the 22 types (`city` a Location, `organization` an Institution), with how many pages each would type; it is applied only with `--import-map`, or when you answer yes to the question a run at a terminal asks, your own `--map` winning for any tag it names, and the page keeps its own tags. The page text becomes the description as Markdown. A sidebar or infobox row becomes a field when its key matches one (`Height` is `height`), and a titled link list (`Allies`) becomes a link field when it matches one and its targets fit; otherwise each link becomes a Relation element named by the list's title. A timeline becomes a Narrative with supertype `Timeline` that holds its Events, with a child Narrative for each lane; the events keep LegendKeeper's raw minutes and formatted dates beside them. The calendar a timeline uses becomes a Construct (supertype `calendar`) holding LegendKeeper's calendar whole; when the calendar profile can say it exactly (of the presets: Gregorian, Harptos, Eberron, Exandria and Greyhawk) it also carries `atlas_calendar`, the events get `start_date` and `end_date` in days and the world's time unit is `day`; otherwise (Scrolls, whose later eras restart their years) the dates are left unset and the report says why. What LegendKeeper hides stays hidden: a hidden page is imported with `hidden: true` (and every page under it), a hidden tab on a visible page becomes its own hidden Narrative, and so does each Secret block, the page keeping only its visible text, so nothing is dropped and nothing secret turns public. Templates are imported marked `x_legendkeeper_template`, and the tutorial pages a new project starts with are imported like the rest, since nothing marks them. Whatever has no field is kept as `x_legendkeeper_<key>`, and the report names every key, link, document and hidden thing. Ids come from LegendKeeper's ids, so a second import of the same project gives the same elements. The key is sent to LegendKeeper only, never written or printed. No AI. From the export file or the API, a map becomes a Map (its width and height from the map's bounds; `image_url` the image's address as LegendKeeper gives it, so the picture loads only as long as it stays on LegendKeeper's host) and each pin on it a Pin placed on the element it links, its position in image pixels counted from the map's bottom left as OnlyWorlds counts it (LegendKeeper stores it at zoom 0, so it is scaled by 2^max_zoom, and the report names each map's scale; a map with no max_zoom gives its pins no position rather than a guess), LegendKeeper's own position, icon and label kept beside it. A board becomes a Map with supertype `Board` (no image; its width and height the canvas's extent, positions counted from its bottom left as on a map, each shape placed through the frames and groups it sits in), its records kept whole in the folder's `records/legendkeeper/boards/<document id>.json` (the Map names the file in `x_legendkeeper_board_record`; `records/RECORDS.json` marks them private when a board is hidden or shows a hidden page) so the canvas can be restored: each page card a Pin on the card's page (a card showing another board a Pin on that board's Map, which takes this one as its `parent_map`), each frame a Zone with a Marker at each corner, each arrow bound at both ends to page cards or frames a Relation with supertype `Board link` between them (one that links a thing to itself is counted instead), and each sticky note and text a Narrative (supertype `Note`) with a Pin; the rest (shapes, drawings, images, bookmarks, the other arrows) is counted in the report, and what the source hides stays hidden on a board too. A map feature that is not a pin is named and not read. Read on two real export files of one tutorial project (six pages typed by hand, then a map of its own with two pins, the placement measured on both); the API road has been walked on two test projects, and on its tutorial map the API puts the same 16 pins on the same pixels as the export file.

A campaign kept in [Kanka](https://kanka.io/) becomes a folder from Kanka's own JSON export (Campaign, Settings, Data, Export, JSON):

```bash
python -m onlyworlds.kanka export.zip my-world --plan   # what would become what; writes nothing
python -m onlyworlds.kanka export.zip my-world
```

```python
from onlyworlds.kanka import import_kanka

report = import_kanka("export.zip", "my-world")
print(report.render())
```

Each Kanka module becomes its type: characters Characters, locations Locations, organisations Institutions, notes, quests and journals Narratives (the text in `story`), families, races, items, creatures, events, abilities and maps their types, and any other module a Narrative with supertype `Article` (the module's folder as subtype). The entry becomes the description as Markdown, with the posts after it under their own headings; a mention becomes a link to the entity's element, `[its name](ow://<type>/<id>)`, or its name alone when a visible text names a hidden entity. A location's parent becomes `parent_location`, a character's places `location`, its appearance and personality traits `physicality` and `mentality`, and an attribute named like a field (`Architecture`) fills it. A relationship becomes a Relation, and a two-way one is one Relation, not two. Exact duplicates (the same relationship or post made twice) fold into one, and the report names each fold. What Kanka hides stays hidden: a private entity is imported with `hidden: true`, a private post becomes its own hidden Narrative, and a visible entity's private details go into one hidden Narrative beside it, so nothing is dropped and nothing private turns public. Kanka's starter entries (`[Your Character Name]`, ...) are imported like the rest, since nothing in the data marks them, and the report names them. A tag becomes a Narrative that links each element carrying it, except that a visible tag never links a hidden element (the report names it). An entity's picture is followed into Kanka's `gallery/`: the element keeps the upload's uuid, name and extension as `x_kanka_image` and the report lists it, but the image file itself is not imported, since the folder format has no place for image files yet. Everything without a field is kept as `x_kanka_<key>`. Ids come from Kanka's ids, so a second import of the same campaign gives the same elements. No AI. Read on two real Kanka 3.15 exports of characters, locations, organisations, notes, a tag and a gallery; the other modules are built on the same shape and have not been seen in a file yet.

A world kept in [World Anvil](https://www.worldanvil.com/) becomes a folder from World Anvil's own export (world settings, Export World, Export this World). It opens a page, not a download: save that page from the browser as HTML, then:

```bash
python -m onlyworlds.worldanvil --file the-quay-world-export.html my-world --plan   # what would become what; writes nothing
python -m onlyworlds.worldanvil --file the-quay-world-export.html my-world
```

```python
from onlyworlds.worldanvil import import_worldanvil

report = import_worldanvil("the-quay-world-export.html", "my-world")
print(report.render())
```

Each article becomes its template's type: Character a Character, Species a Species, Geographic Location a Location (and Settlement, Organization, Item, Ethnicity, Myth / Legend, Vehicle, Profession and a few more, by one table, `TEMPLATE_TYPES`); an article of any other template becomes a Narrative (supertype `Article`, the template's name as subtype). The body becomes the description as Markdown. A link to another article becomes a link to its element, `[its text](ow://<type>/<id>)`, or its text alone when a visible text names a hidden article, with the linked element kept by id in `x_worldanvil_mentions`; a mention World Anvil left unresolved (`@Ada`) stays as you typed it, and the report names it. A template field named like a field (`Height`) fills it; every other (`Gender`, `Eyes`) is kept as `x_worldanvil_<field>`. The article's category is kept as `x_worldanvil_category`, and its creation, last update and publication dates as ISO dates (`x_worldanvil_created`, `_updated`, `_published`; a date the door cannot read exactly is kept as printed and named). The author is named in the report, never written into the world. What World Anvil hides stays hidden: an article that is not public is imported with `hidden: true`, and a Secret block becomes its own hidden Narrative, so nothing is dropped and nothing private turns public. The report names every field, link, mention and hidden article, and anything in the page the door did not read. Ids come from World Anvil's article ids, so a later export of the same world gives the same elements. No AI. Read on two real exports of a small world on a free account (three articles, links, a category); private articles and Secrets (a paid feature) have not been seen in a file yet.

A project kept in [Campfire](https://campfirewriting.com/) becomes a folder from Campfire's own export (File, Export Elements, the html format, Select all Elements). It is a document, not data, and the door reads it as one:

```bash
python -m onlyworlds.campfire --file "Campfire Export.html" my-world --plan   # what would become what; writes nothing
python -m onlyworlds.campfire --file "Campfire Export.html" my-world --project "Harbour Town"
```

```python
from onlyworlds.campfire import import_campfire

report = import_campfire("Campfire Export.html", "my-world", project="Harbour Town")
print(report.render())
```

Each element heading becomes an element, its description the description. The file names no module, so the type is read from the template's own panel words (a Basic Information panel with Place of Residence is a Character, Location Details a Location; Species, Cultures, Items, Languages, Religions, Philosophies, Systems, Magic and Maps are mapped too, by one table, `MODULE_TYPES`); anything else becomes a Narrative (supertype `Article`). The report names, for each element, the panel words its type was read from. Every filled panel value is kept as `x_campfire_<panel>_<label>` (`x_campfire_basic_information_full_name`), a text panel as `x_campfire_<panel>`; an em dash is empty and not written. A document carries no ids, no links and no hidden marks, and the report says so each time: ids come from each element's type and name, so a later export gives the same elements only while the names hold. The file names no project either: `--project NAME` names the world and keys every id on it, so two projects exported under Campfire's default title, "Campfire Export", stay apart; without it the world takes the document's title. The one panel value that makes links is a Character's Place of Residence that names a Location in the same export: it becomes the Character's `location`, and a Relation with the supertype `Home` that says they live there. No AI. Read on one real export (a Character and a Location); the other modules have not been seen in a file yet.

What you wrote in [CartoVox](https://cartovox.org) becomes a folder from CartoVox's own backup (Export, Complete project backup):

```bash
python -m onlyworlds.cartovox my-world.cartovox my-world --plan   # what would become what; writes nothing
python -m onlyworlds.cartovox my-world.cartovox my-world
```

```python
from onlyworlds.cartovox import import_cartovox

report = import_cartovox("my-world.cartovox", "my-world")
print(report.render())
```

A CartoVox world is mostly the program's: hundreds of towns, realms and peoples nobody wrote. The door brings your words and what they name, and leaves the rest, counted in the report. Your entries become elements by their category (`CATEGORY_TYPES`: a faction or a faith an Institution, a magic a Construct, a note a Narrative), and so do your character pages, imported pages, dated events and story pins; ties and relationships become Relations. A town, realm or people of the program's comes along when an entry of yours links it, names it in a field, applies to it or is tied to it, with its name and `x_cartovox_generated: true` and none of the program's text. A name becomes a link only when it can mean one thing: your own page comes before a town of the same name, and a realm you renamed is found by its old name too. A field with no home in the type stands in `x_cartovox_fields` as you wrote it. A `> [!secret]` block leaves the visible text and becomes a hidden Narrative of its own, and what CartoVox marks as hidden comes hidden. When something that came over has a place on the globe there is one Map with a Pin for each. The book stays in your backup, and the report says so. Ids come from the world's own id in CartoVox, so a later backup finds the same elements, also after a rename.

A character card or a lorebook from [SillyTavern](https://github.com/SillyTavern/SillyTavern) becomes a folder from the file itself: a card as a PNG or as JSON, a lorebook ("World Info") as JSON.

```bash
python -m onlyworlds.sillytavern mara.png my-world --plan   # what would become what; writes nothing
python -m onlyworlds.sillytavern mara.png my-world
```

```python
from onlyworlds.sillytavern import import_sillytavern

report = import_sillytavern("mara.png", "my-world")
print(report.render())
```

A card becomes a Character: its description the description, its personality `mentality`. The scenario, the first message and each alternate greeting become a Narrative each, and so does every entry of its lorebook (supertype `Article`), all of them linked to the Character. A lorebook on its own becomes its entries. An entry you switched off comes along, and the report counts them; an entry that came out of an OnlyWorlds world gets its type back. The keys that wake an entry, the example messages, the tags and everything else the app needs are kept under `x_card_`, and the report names whatever is not. A PNG's own picture goes into `media/`, without the card's text, which lies in the same file, and the Character shows it. **A card's hidden instructions come along too** (the system prompt, the notes): whoever can read the world can read them, so the report says which Character has which. Nothing in these files is marked private, so nothing comes hidden. The same file gives the same world again; a card with a sentence changed comes in as a new one.

Every door names an element from the export's own text where it can. Where it cannot, the name is made, and the report says so in one line a kind, with the count and the pattern; nothing is added to the element. A made name is joined (the export's words with the door's between them: a LegendKeeper map document becomes a Map named `<resource>: <document>`) or the door's own, for a thing the export never names (a frame's corner Marker, `<frame>: corner 1`; a Kanka entity's private details, `<entity>: hidden details`). Each door lists what it makes in `MADE_NAMES` (`onlyworlds.legendkeeper.MADE_NAMES`, ...), one `MadeName` a kind, and `MadeName.fits(type, name)` tells whether a name has a kind's shape; the report's `made_names` holds the counts. The Notion door makes none.

## Export to OKF

A world folder can be exported as a valid [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format) (OKF) 0.3 bundle, as the spec stands at one pinned commit (`onlyworlds.okf.OKF_COMMIT`): one markdown file per element, with its fields in the frontmatter, its text under headings and its links (in-prose `ow://` references included) as markdown links, plus an index per type and a root index carrying the world's name as the bundle's `title`. This needs PyYAML, which the rest of the package does not:

```bash
pip install "onlyworlds[okf]"
python -m onlyworlds.okf moppetopia moppetopia-okf
```

```python
from onlyworlds.okf import export_okf

report = export_okf("moppetopia", "moppetopia-okf")
print(report.elements, "elements,", len(report.notes), "notes")
```

A hidden element (`hidden: true`) is hidden from whoever the world is handed to, and a bundle is handed on: it is left out unless you pass `--hidden` (`hidden=True`), and nothing of it is written, its name included (no file, no index line, links to it left out, an in-prose reference reduced to its own label); `report.hidden_left_out` and world.md's `onlyworlds_export` block count it. Kept, its frontmatter says `hidden: true` and every link to it `(hidden)`.

The output directory must not exist yet. Anything the export leaves out (a file that isn't an element, a key that isn't a field, a link to the wrong type) is listed in `report.notes`; the command prints these on stderr. The same folder always gives the same bytes. What a bundle never carries: the server's bookkeeping (`change_seq`, `created_at`, who wrote what) and the world's key, so a bundle is a copy to read elsewhere, not a folder to sync.

## The Markdown pack

A world as a few merged Markdown files, sized for an AI notebook with source caps (NotebookLM: 50 sources a notebook, 500,000 words a source; Claude Projects: 30 MB a file). No extra needed:

```bash
python -m onlyworlds.pack moppetopia moppetopia-pack          # a world folder
OW_API_KEY=ow_r_… python -m onlyworlds.pack --api moppetopia-pack   # the key's world
```

`00-world.md` says which kind of key made the pack (the owner's, a member's with its role, a Character's view; never the key), then holds the world's own fields and an index of every element; then one file per element type, each element a `## Name` section with its fields in schema order and every link written as the name and type of what it points to. Room elements, proposed elements, hidden elements and extension fields are left out unless asked (`--rooms`, `--proposed`, `--hidden`, `--extensions`). A hidden element (`hidden: true`) is hidden from whoever the world is handed to, never from you: left out, nothing of it is written, its name included (a link to it is left out, an in-prose reference keeps only its own words), and `00-world.md` counts it in its opening lines; with `--hidden` each kept one is labelled `hidden` under its heading, on its index line and on every link to it. A proposed element is an AI seat's new element not yet reviewed (it carries `x_review_proposed`) and is not canon: `00-world.md` counts the ones left out in its opening lines, and with `--proposed` each kept one is labelled `proposed, not yet reviewed` under its heading, on its index line and on every link to it; a file past a cap splits into parts, and small files merge when the parts would pass the source cap (`--words`, `--bytes`, `--files`). Nothing is invented and nothing is cut: an unresolved link stays as its id, an oversize element gets a file of its own. A world with its own words for the types (`x_names`, below) gets them on its headings and element lines, the standard's type in brackets for the AI: `### Employees (Character)`; file names keep the standard's slugs. The output directory must not exist yet; the same world gives the same bytes. Beside it: the OKF bundle (above) is one file per element with frontmatter and links as paths, for knowledge tools that follow links; the pack is merged prose for a notebook that reads it whole.

## Proposed changes

A member can propose a change for a keeper to accept instead of writing it, and a world's owner can make every AI seat work that way:

```python
row = client.propose("character", cid, {"reputation": "Feared"}, evidence="Chapter 12")
for p in client.walk_world_proposals(state="open"):  # newest first; keepers see every row, others their own
    ...
client.accept_proposal("character", cid, row["id"])  # the keeper's own write; StaleProposal when a proposed field moved
client.decline_proposal("character", cid, row["id"], reason="not yet")
client.withdraw_proposal("character", cid, row["id"])  # the proposer's
client.review_new_element("character", new_id, "accept")  # a marked new element; decline deletes it
```

With **AI seats propose, a person accepts** on for the world (`agent_writes_proposed` on `get_world()`, read-only), a seat's `patch`, `upsert` or link edit raises `ProposedError` (`.proposal`) instead of returning a body that is not the element; `push` counts those as `proposed` and never resends one. A seat's new element lands marked (`x_review_proposed`) and the queue lists it as a `kind: "new_element"` row beside the proposals (`kind: "proposal"`); a keeper settles it with `review_new_element` (422 `not_proposed`, `is_not_proposed`, when there is no mark). A proposal's `fields` holds only what differs from the element, and a PUT's `omitted` names the fields it would empty; a seat's write that changes nothing makes no row and answers 200. The doctor's flag 12 reports the queue's open and lapsed rows, the proposals and the marked new elements counted apart.

## The doctor

The doctor checks a world and reports what its keeper should look at, each finding with the element and the reason. It only reads: it never changes a file or sends a write.

```bash
python -m onlyworlds.doctor moppetopia            # a world folder
OW_API_KEY=ow_r_… python -m onlyworlds.doctor --api   # the key's world (OW_API_PIN when the key needs one)
```

```python
from onlyworlds import read_folder
from onlyworlds.doctor import doctor_folder

report = doctor_folder(read_folder("moppetopia"))
for finding in report.findings:
    print(finding["flag"], finding["element"], finding["reason"])
```

It looks for links to elements that are not there, Events that end before they start, elements with no links in or out, two elements of one type whose names collide once case, character width, spacing and punctuation are folded (a name shared across types, such as a Location and its Pin, is not one), stubs never filled (a known-of element older than `--days`, or an element with no text in any of its type's text fields, on every type but map, marker, pin and relation), and a charter Law untouched after `--changes` changes in the feed. On a folder it also checks `world.json`: a `format_version` older than this package's (flag 9), and an `api_key` in a `world.json` that git tracks (flag 10). On both doors it reads the world's own house rules (flag 11, the checks profile: `x_checks_rules` on the world's Charter, the newest Law with supertype Charter that carries the mark `x_charter_of`, applied by `onlyworlds.apply_checks`) and names every element a rule finds short, with each rule's scoped and short counts, and every rule it cannot apply, with why; an older marked Charter is a finding, its rules not applied; a Law with supertype Charter and no mark is lore, not a Charter and not a finding, and its rules are never applied. Flag 14 names a marked Guide or Domain whose links name an element that is not in the world or a hidden one (every other reader is served the Guide or Domain without it; not through a guest key, and the hidden half only through a key that is served hidden elements). Flag 15 looks at the strand, the World's `x_strand`: a story or an Event, a Character and a Location that say what the world is about. It names a value it cannot read, an id that is malformed, names nothing or names the wrong type of element, one id given twice, a story and an Event both given, a Character with no `location`, and two of the three that no link joins (in the older form, an Event that is not in the story's `events` or a Location that is not in the Event's `locations`). `evidence["problem"]` says which in one word; a part nobody has chosen yet is no fault, a world with no strand skips the flag, and what a key cannot see is listed under `not_checked`, never reported as missing. On a spine world (one where an element carries an `x_spine_` key), flag 13 reads each element with `read_spine_element` and names an off-list supertype on a listed type, every value the reader drops and a probe not in the probe form; then, on a source world, it checks that each row (an Object, Construct, Location or Law of a listed kind, the Charter too) is kept by exactly one Seat (a Title with supertype `Seat`, through its field for the row's type; any other Title neither owns nor counts), that every `x_spine_depends_on` id is in the world (not through a guest key), that a `legacy` or `provenance` row has an Event with supertype `Retirement` that names it in `x_spine_retires` and links it through its typed field where the type has one (`objects`, `constructs`, `locations`; an Event has no `laws` field, so a Law's retirement is attributed by the key alone; only through a key that sees every element, hidden ones too), that no row is still at `gone` (its retirement is unfinished), and that no two rows of one row type share a name once trimmed and folded for case (a Seat or any other element is outside that rule). Whether a probe passes and `x_spine_probed` are not checked, and the report says so. A projection (a public world built from a spine, each row naming its keeping Seat in `x_spine_owner`) is marked on its World with `x_spine_projection`, `{source, at}`: `source` the projected-from world's id as a string, a UUID that is no element's id in this world, and `at` the ISO 8601 time of the last rebuild, which must parse; each is a finding on the world otherwise. On a projection only the projection's own checks run: every row must carry `x_spine_owner` (the keeping Seat's name in the source, which need match nothing in the projection) and no element may be hidden; the source's checks do not run there, and the report names each. On an unmarked world `x_spine_owner` is a finding (the projection's third check), and a malformed mark is a finding on the world, which is then read as unmarked. Each check says how much it could compare, and one it cannot run (a folder has no change feed; nothing records whether a message was read) is listed with the reason, never counted as clean. A finding on a message or a room thing (supertype Message, Board, Work item, Spec, Heart, Vote or Sitting) is marked `"kind": "message"` and listed last, outside the count of things to look at. `--json` prints the same report for a tool, and `--packet` prints the findings as work packets (the `packet` extension profile: a Relation with supertype `Work item`, its elements with a reason each under `x_packet_elements`, a JSON array, empty when clean) for a tool that lands them in a world or a parlor. The exit code is 0 when there is nothing to look at, 1 when there is (a message finding too), 2 when nothing could be read.

On a folder, the report names first what it could not read as an element (`report.unread`, each a `file` and a `why`): a file that is not JSON, is nested more than 200 deep or holds a number that is not finite, is not an object or has no `id`, a file whose extension is `.json` in another spelling (`M.JSON`), a second file of one id, a directory that is no type's (the type word in lower case), a link where the folder's own file or folder would be. Every check ran on the rest, so an element in such a file counts as not there and a link to it reads as a link to a missing element; any unread file makes the exit code 1. A dot-prefixed file is a tool's litter and is not listed.

The API door reads the key from `OW_API_KEY` and the PIN from `OW_API_PIN`, or from the toolkit's `ONLYWORLDS_API_KEY` and `ONLYWORLDS_API_PIN` when those are not set.

## The lint

The lint checks a world folder's shape against the schema: a file outside the 22 type folders, a missing or duplicate `id`, a key that is not a field of its type, a value of the wrong shape, a link that does not resolve inside the folder or points at the wrong type. The doctor reads what a world says; the lint reads how it is written down.

```bash
python -m onlyworlds.lint moppetopia
```

One line per problem, then the count it checked. A file whose JSON Python cannot hold (nested too deep, or a number too long) gets one line saying it was not read, and the check goes on. Exit 0 when clean, 1 with problems, 2 when the folder is not a world folder, 3 when nothing it read has a problem but a file was not read. The checker is schema-dist's own `walk/lint_folder.py`, copied byte for byte at this package's schema pin and run on the dist's `schema.json`, so it gives the same report as the dist's command and needs no YAML library. From code: `onlyworlds.lint.lint(folder)` returns the report (`problems`, `warnings`, `summary`).

## Errors

A failed call raises `ApiError` with the API's `code`, `param` (the field that failed) and `doc_url`, and flags for the cases you handle differently: `is_validation_error`, `is_auth_error`, `is_not_author`, `is_owner_only`, `is_id_conflict`, `is_resync_required`, `is_busy`, `is_precondition_failed`.

To write only if nobody changed an element since you read it, pass its `change_seq`: `client.patch("character", el["id"], {"name": "Mine"}, if_match=el["change_seq"])` (on `edit_links` too). If it moved, nothing is written and `PreconditionFailed` is raised, whose `current` is the element as it is now. The server never merges: compare the copy you edited from with `current`, and send again with `if_match=current["change_seq"]` or ask which version to keep.

## The change feed

```python
walk = client.walk_changes(saved_cursor)  # None for everything
for op in walk:
    ...  # op["op"] is "upsert" or "delete"
saved_cursor = walk.cursor  # opaque: keep it, don't parse it
```

To poll for news, `client.head()` reads where the feed is now, `{head, cursor, epoch, unchanged}`, without a page. The client keeps the last answer's `ETag` and sends it back as `If-None-Match`, so a poll where nothing moved is a 304 that keel does not count against the request budget, and `head()` then answers what it last saw with `unchanged=True`. Walk when `head` or `epoch` differs from the ones you last applied, and sleep between polls yourself: the package never sleeps for you. The method's docstring has the loop.

## A Character's context as text

`onlyworlds.draught_text(draught)` gives one Character's context packet (`client.draught(character_id)`, full or compact) as plain text to paste into a prompt or a note. It reads the packet alone and calls nothing, and the npm SDK's `draughtText` gives the same bytes. The title claims only the read's horizon ("dated up to Year 300"), never what the Character knew, and the last line says only what the budget left out; the messages and proposed elements that `cut` counts because you did not ask for them stand on a line before it.

```python
from onlyworlds import draught_text

text = draught_text(client.draught(character_id))
```

## Schema

The 22 element types and each field's kind are generated from the published [schema distribution](https://github.com/OnlyWorlds/schema-dist); `onlyworlds.SCHEMA_VERSION` and `onlyworlds.SCHEMA_DIST_TAG` say which one. `onlyworlds.PUBLIC_FIELDS` names, per type, the fields OnlyWorlds shows on a known-of element (one a guest sees only one step out) beside its name and description. The package's own version doesn't track the schema's.

### The room

A parlor (a chat room on a world) keeps its lines, board entries, work items, specs, hearts, votes, sittings and member cards in the world as ordinary elements, told apart by type and supertype and marked with `x_room_of` (the id of the world or sitting the room belongs to). `onlyworlds.ROOM_PAIRS` is the room profile's list of those `(type, supertype)` pairs, and `onlyworlds.is_room_element(element)` is true when a body or a `FolderElement` matches one (trimmed, case-blind, the whole word) and carries the mark. A pair without the mark is lore: a novel's letters are Narratives with supertype Message.

```python
from onlyworlds import is_room_element

# a lore view, unless the person asks for the room
lore = [el for el in folder.all_elements().values() if not is_room_element(el)]
```

A lore view (a list, a count, search, a graph, a story's context, a survey) leaves room elements out unless the person asks; the room's own views show them whole, and a writer writes them like any element. The world's charter (a Law with supertype `Charter`), its guide and its domains (Constructs with supertype `Guide` or `Domain`) are reading aids when they carry the mark `x_charter_of`, the id of the world they belong to: `onlyworlds.is_charter_element(element)` is true for one (pair and mark, matched as `is_room_element` matches). A tool's front door shows them first and a lore view leaves them out; the pair without the mark is lore (a kingdom's Charter in a novel's world). A reading aid is not a room element. `onlyworlds.reading_aid_of(element)` reads the pair alone, mark or not, and answers `"charter"`, `"guide"`, `"domain"` or `None`: which aid a tool would offer to mark it as. The profile: [`profiles/room.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/room.md) in the schema distribution. Both marks, `x_room_of` and `x_charter_of`, are read by presence: any value but `None` counts, a string only when something is left after trimming it.

`charter_of(world, reader)` reads the three aids as one reader sees them, the packet a front door shows first: `{charter, guide, domains}`. `charter` is the newest marked Charter (`{id, name, rules, skill}`: its `x_checks_rules` as stored, and the Objects its text names, by any `ow://` form, a site address or a bare id, that the reader sees, at most five), `guide` the newest marked Guide (`{id, name}`), and `domains` every marked Domain the reader sees (`{id, name, sentence, hubs}`), in the Guide's order first, then by name. `domains_of(world, reader)` is the list alone. The world and the reader are the lens reader's (below); a world open to anyone carries `open: True`, and a public reader of any other world reads nothing. The API serves the same packet as `reading_aids` on `GET /me`. The profile: [`profiles/charter.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/charter.md).

`design_parts_of(world, reader)` lists the design parts that reader reads, each `{type, id, state}`: when `charter_of` finds a Charter for the reader, every Object or Construct served whole (never a known-of stub) whose `subtype`, trimmed and folded, is `in design` or `locked`. With no Charter for that reader it answers `[]`, and `locked` is an ordinary subtype. `talks_of(element)` reads the talks a line in the room is in: each id in its `objects` as `{"type": "object", "id": ...}` and each in its `constructs` as `{"type": "construct", ...}`, read as written; anything that is no line answers `[]`. `report_talks_of(narrative)` reads a report's `objects` and `constructs` the same way: the talks a reader shows the report with.

### Lenses

A lens is a saved way of reading a world: a Construct with supertype `Lens` (`is_lens(el)`) whose links are its anchors and whose `x_lens` is the recipe (`depth`, `types`, `window` or `from` and `to`, `undated`, `changed_within`, `show`, `budget`, `mail`, `notes`). `resolve_lens(world, lens, reader, as_of=None, clock=None)` resolves it for one reader over a world snapshot, the same answer as the npm SDK's `resolveLens`: the kept ids and their rows in the profile's order, the cut counted by reason, and the mail part when the lens names a mail rule. A template (`is_template(el)`, subtype `Template`) resolves to nothing; `lenses_in_use(membership, character.get("x_lens_uses"))` gives the lenses a seat reads (the membership's choice wins).

```python
from onlyworlds import is_lens, resolve_lens

lens = next(el for el in elements if is_lens(el))
r = resolve_lens(
    {"elements": elements, "members": members, "now": 1200}, lens, {"rung": "contributor", "character": me}
)
r["kept"], r["rows"], r["cut"]  # ids in order, rows as show makes them, e.g. {"budget": 3, "after_as_of": 1}
```

The world holds the elements as the owner is served them; the reader's `rung` (`owner`, `contributor`, `guest` with its `whole` and `known_of` ids, `public`) decides what it sees, and an owner reading `as` another reader keeps the owner's two counts (`anchor_not_visible`, `not_visible`), which no other reader ever carries. A value outside the profile's table makes the lens unreadable: `r["unreadable"]` names the key. The profile: [`profiles/lens.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/lens.md).

`DATE_FIELD` is the profile's date table (each dated type's date field; the ten timeless types are not in it), and `date_of(el)` is an element's date as that table reads it: the whole number in its type's date field, else `None`. A timeline or a horizon dates elements exactly as the lens reader's fence does.

`world_graph(world, reader, *, lens=None, as_of=None, clock=None, rooms=False, hidden=False, proposed=False, map_space=False)` reads the same snapshot, for the same reader, as nodes and edges: `nodes` (`{id, type, name, family, icon}`, by id; `family` is the colour word the schema distribution's presentation defaults give the type, `blue`, `green`, `pink` or `amber`, a key for drawing the 22 and never a label), `edges` (`{source, field, target, index}`, one per link, by source, field and index), `edges_cut` (links to elements that are not nodes, by reason; with a lens, `outside_lens` counts links to elements the reader sees that the lens left out), `cut` and `unreadable` (the `x_lens` key a lens could not be read by, else `None`). Room elements, hidden and proposed ones and map space (Maps, Pins and Markers; a Zone is a node like any other) are out unless a flag brings them back (`hidden` and `proposed` are a keeper's alone, the owner's or a co-builder's, and a public reader takes no flag); the reading aids are out too, counted `reading_aid`, and no flag brings them back; with `lens` the nodes are exactly what the lens kept, an aid among them when the lens names its pair in `types`.

```python
from onlyworlds import degree_of, world_graph

g = world_graph({"elements": elements}, {"rung": "owner"}, rooms=True)
g["nodes"], g["edges"], g["edges_cut"]  # e.g. {"map_space": 2, "hidden": 1}
degree_of(g)  # each node's edges, in or out: {id: count}, "most linked" for a finder
```

### A world's own words

A world may name its types in its own words: in a work world a Character is an *Employee*. The map is `x_names` on the World (`world.json` in a folder), and only what a person reads changes; the API, the folder and every id keep the standard's names. `onlyworlds.type_word(world, element_type, supertype=None, many=False)` gives the word to print, or `None` for the standard's name:

```python
from onlyworlds import type_word

word = type_word(folder.world, "character", many=True) or "Characters"
```

The profile: [`profiles/names.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/names.md).

### Addresses

An element has one address in three spellings: the site's `https://www.onlyworlds.com/w/<world id>/<type>/<id>`, `ow://<type>/<id>` inside a world, and `ow://<world id>/<type>/<id>` across worlds. A world by itself is `https://www.onlyworlds.com/w/<world id>` or `ow://<world id>`. Any of them may carry a moment, `@<step>` on the world's time line, and a lens, `?lens=<id>`.

```python
from onlyworlds import AddressError, element_address, parse_ow_link

link = element_address({"form": "text", "type": "character", "id": element_id})
reading = parse_ow_link(text)  # AddressReading: form, world, world_is_slug, type, id, lens, moment, canonical
# a refusal raises AddressError: err.reason is the profile's name ("bad_id", "uppercase", ...)
```

A field that holds an address is text: never fetch or resolve it on the server. `parse_ow_link` reads one string whole, so `ow://object/<id>.` is refused. In prose, `read_ow_link_at(text, index)` reads the address that starts at `index` and answers an `AddressAt` (`reading`, `end`: the index just past it) or `None`; the address continues past its id only with `@` and a moment and `?lens=` and a lens, so a full stop, another query key and a fragment are left as prose. `find_ow_links(text)` finds every address in a text, each an `AddressFound` (`start`, `end`, `reading`). The profile: [`profiles/address.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/address.md), with its fixture, which is this module's test.

### Names in prose

`name_finder` reads a world's element names once and answers a function that finds them in any text, so a tool can show which words are elements: a mark for a reader, a suggestion, a link a person chooses to make. It finds and never writes.

```python
from onlyworlds import name_finder

elements = [{"id": "a1", "name": "Iron Gate"}, {"id": "b2", "name": "Kira"}]
find = name_finder(elements, case="exact")  # once per world
found = find("Kira's watch ends at the Iron Gate.")
# [NameFound(start=0, end=4, element=elements[1]), NameFound(start=25, end=34, element=elements[0])]
```

`case` must be given: `"exact"` for a page that marks names unasked, `"folded"` (case ignored) for an editor that only suggests. The rule, the same in the npm SDK's `nameFinder`:

- A whole name only: the character on each side is not a letter, a combining mark, a decimal digit or an underscore, in any script. `Kira's` and `Kira-led` hold the name; `Kiran` does not.
- A name is trimmed and is three characters at least. Where several names start at one place, the longest whole one is taken.
- A name two elements share is never answered, and nothing inside it is: the text stays plain there. `find.shared` lists those names, each a `NameShared` (`name`, `elements`), so a tool can say why a name never links.
- Nothing is read inside an address or a Markdown link `[label](target)`.
- Every mention is answered, in order. `element` is the object you passed in; `start` and `end` count code points (the npm SDK counts UTF-16 units).

`names` gives the names an element is found by, such as a tool's own aliases: `name_finder(elements, case="folded", names=lambda el: [el["name"], *el.get("aliases", [])])`. Which elements go in is yours to choose. Three limits: text is compared as written, with no Unicode normalisation; a space in a name matches that one space; and in a script written without spaces between words (Chinese, Japanese, Thai) a name is whole only between punctuation or spaces. The work for one text grows with its length alone, whatever the names and however many.

### Open with

The rows of an "Open with" menu for a world or one of its elements: the site's page first, then each listed tool that has a link for it, in the tools list's order, each with the word it says when it cannot open now. `onlyworlds.TOOLS` is the [OnlyWorlds tools list](https://github.com/OnlyWorlds/tools) as of this release.

```python
from onlyworlds import TOOLS, openers_for, parse_ow_link

rows = openers_for(TOOLS, "element", parse_ow_link(link), {"audience": "member", "signed_in": False})
# [{"id": "onlyworlds", "name": "onlyworlds.com", "href": ..., "state": None},
#  {"id": "atlas", "name": "Atlas", "href": ..., "state": "Sign in to Atlas first"}, ...]
```

`surface` says what the page knows and nothing is guessed: `audience` (`member` or `public`, the signed-out reader: the public sees the rows that need nothing, and a tool that needs an account as a row that says "Needs an account" and opens nothing, unless its row says it opens a public world with no account (`open.opens_public`); a tool that needs the device is not there), `signed_in` (`None` when the page cannot know, and then no row says so), `browser` (False in a desktop app), `phone`, `online` (False with no connection: every row whose link is a web address then says "Needs a connection"), and `tool`, the page's own client name, whose row says "You are here". The npm SDK's `openersFor` gives the same rows.

A tools row the function cannot read (not a mapping, no string `id` or `name`, or an `open` value outside the tools list's format) is left out, and the rest of the menu answered. Pass `on_skip` to hear each such row as an `OpenerSkip` (`id`, `index`, `reason`); without it, one `UserWarning` per call names them.

### Family ties

Who a Character's parents, spouses, children, brothers and sisters are, read from a world's Relations by the [family ties convention](https://docs.onlyworlds.com/docs/schema/conventions#family-ties). `family_tree` reads the elements once; `of(id)` then answers one person, one step each way, in ids.

```python
from onlyworlds import family_tree

tree = family_tree(elements)  # a whole world, or its Characters and Relations
family = tree.of(character_id)
[parent["id"] for parent in family["parents"]]  # None for a parent the world records and does not name
[(union["partner"], union["children"]) for union in family["unions"]]
[(sibling["id"], sibling["half"]) for sibling in family["siblings"]]  # half: None when it cannot be told
```

A person a Relation names who is not among the Characters read keeps their place with `known` False. `loop` is the shortest line that makes a person their own ancestor, else `None`, and `tree.unread` lists the `Parent` and `Marriage` Relations that could not be read, each with its reason. Room elements are never read; pass `hidden=True` or `proposed=True` to read what carries those marks too. The npm SDK's `familyTree` gives the same answers.

### Who lives, holds and works where

A Location has no field for its owner or the people who live and work there: each is a Relation with the supertype `Home`, `Holding` or `Staff`. `location_ties` reads them by the [location ties profile](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/location-ties.md), as they stand at the world's now.

```python
from onlyworlds import location_ties

ties = location_ties(world, elements)  # the World's own keys, and a whole world as the reader is served it
ties.home_of(character_id)  # a Location's id, or None: the world does not say
ties.at_home(location_id)  # who lives there, and which Institutions are based there
ties.holders_of(location_id)  # [LocationTiePair(id="...", word="Owner")]
ties.staff_of(location_id)
```

`bases_of(institution_id)` gives where an Institution is based, `holdings_of(id)` and `works_at(id)` ask from the other side, and `ties.ties` lists every tie that counts, each with its Relation. A Character's `location` is where they are now and is never read as a home. A hidden Relation or one that is still a proposal is left out unless you ask for it (`hidden=True`, `proposed=True`).

### A book, read partway

What a reader partway through a book has met, by the [reveal profile](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/reveal.md): a companion page can show them the book's people and places without giving away the end. The book is a Narrative, and its parts, chapters and scenes are Narratives inside it (`parent_narrative`), in their `order`.

```python
from onlyworlds import reveal

book = reveal(elements)  # a whole world, as the reader is served it
here = book.at(chapter_id)  # the last chapter they finished, never the one they are reading
if here is not None:
    here["elements"]  # what may be shown, without its links to what is still to come
    here["taken_back"]  # ids a later chapter says were never so: show them as taken back
    here["one"]  # groups of ids that are one person by now, under several names
    here["called"]  # by id, the names the book has given an element later than its own
```

`met` lists every id met, and `left_out` each link that `elements` leaves out. `None` means there is no reading: no Narrative has the id, or it stands in its own ancestor. Whole elements are hidden, never words: a Character's description is as it was written, so one that tells the ending still tells it. Room elements are never read; pass `hidden=True` or `proposed=True` to read what carries those marks too. The npm SDK's `reveal` gives the same answers.

### What an element grew from

An element, or a whole world, can say what it came out of: a Character out of a drawing, a Narrative out of a Character, a world out of somebody's notes. The key is `x_grew_from`, and `grew_from` reads it by the [grew from profile](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/grew-from.md).

```python
from onlyworlds import grew_from

grew = grew_from(world, elements)  # the World's own keys, and a whole world as the reader is served it
for seed in grew.of(character_id):
    if "element" in seed:
        seed["element"]["id"], seed.get("part")  # an element of this world, and which part came from it
    else:
        seed["what"], seed.get("by"), seed.get("at")  # anything else, in somebody's own words
grew.of_world()  # what the world itself was made from
```

A seed's `at` is `{"press": link}` where a reader can open it and `{"text": ...}` where not. A seed is somebody's word, never proof, and an empty list means that nobody has said anything, or that this reader may not see it: it never tells which. So never write "no source" from it. Hidden elements and proposals are left out, with every entry that holds the id of one, unless you ask for them (`hidden=True`, `proposed=True`). Give `grew_from` every element you hold: it can't recognise the id of a hidden element it was never given. The npm SDK's `grewFrom` gives the same answers.

### The spine

A world may map a software ecosystem: what is built, where each thing lives, who keeps it and what it depends on. Each kind is a type with a supertype from a closed list (`onlyworlds.SPINE_KINDS`: a `Tool` or a `Package` is an Object, a `Repo` a Location, a `Seat` a Title), and `x_spine_*` keys carry the rest. `onlyworlds.read_spine_element(type, element)` reads one element as the profile does: its kind (or `off-list`), each key as read or `None`, and every value it left out, named in `dropped`.

```python
from onlyworlds import read_spine_element

read = read_spine_element("object", {"supertype": "Package", "x_spine_status": "live"})
read.kind, read.status  # ("Package", "live")
```

Whether a row has one owner, whether its dependencies resolve, whether a retired row's Event names it in `x_spine_retires` and links it, whether a row is still at `gone` and whether two rows share a name is the world's audit, not a reader of one element: the doctor's flag 13 does it. The profile: [`profiles/spine.md`](https://github.com/OnlyWorlds/schema-dist/blob/main/profiles/spine.md).

Not yet: typed element models, the account routes, a snapshot writer.

## Develop

```bash
uv sync --locked
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src tests
uv run python codegen/generate_schema.py --check
uv run python codegen/generate_tools.py --check
uv run python codegen/generate_anchors.py --check
uv run python codegen/generate_directions.py --check
uv run python codegen/generate_casefold.py --check
uv run python codegen/generate_nfc.py --check
uv run python scripts/public_words.py
```

To move the schema pin to a new [schema-dist](https://github.com/OnlyWorlds/schema-dist) tag: `uv run python codegen/repin.py <tag> "<what the new pin moved>"` vendors the tag's tree from a local checkout of schema-dist (the directory beside this one, `$OW_SCHEMA_DIST`, or `--schema-dist <path>`) and rewrites `codegen/schema-pin.json`. It writes nothing unless the tree agrees with its own MANIFEST and with the MANIFEST GitHub serves at the tag. Then run `codegen/generate_schema.py` and the checks above.

Five groups of tests use environment variables to enable their checks:

- `OW_CONFORMANCE_FIXTURE=<path>`: the folder-format conformance fixture from the Atlas repo.
- `OW_OPENAPI=https://www.onlyworlds.com/api/v2/openapi.json` (or a saved copy): checks the client's routes, parameters and fields against the API's own OpenAPI document.
- `OW_LIVE=1`: read-only calls against the demo world, and a few writes to the practice world (its published key and PIN, reset every night), each deleted again.
- `OKF_REFERENCE_SRC=<path>`: the `src/` of an open-knowledge-format checkout, for its reference parser and viewer. The check skips when that code cannot be imported.
- `OW_STAGING_BASE`, `OW_STAGING_OWNER_KEY`, `OW_STAGING_OWNER_PIN`, `OW_STAGING_CONTRIB_KEY`, `OW_STAGING_CONTRIB_PIN` and `OW_STAGING_MEMBERSHIP`: all six are needed for the staging write checks. Each element made is deleted after the test.

Other checks skip when PyYAML or Git is missing, when NTFS cannot hold the test names, when links to files are unavailable, or on a platform the check is not about. These have no environment switch.

CI's `wire` job sets `OW_OPENAPI` and `OW_LIVE` on pushes to `main` and on pull requests. Red there with the other jobs green means the server moved under the client, not that a change broke it.

An AI that needs more than this package can start at <https://www.onlyworlds.com/llms.txt>, a short page that leads on to the tools, the docs and the API.

## Licence and contributions

The code is MIT (`LICENSE`); the data and code of others in it keep their own licences (`THIRD-PARTY-NOTICES.txt`). Issues are welcome: a bug, a wrong word, a thing you could not do. Pull requests are read; a small fix is usually taken as is, and a change to what the package does is better opened as an issue first, since it may already be built or ruled out. A reply can take a few days. A vulnerability goes privately, never in an issue: `SECURITY.md`. What we ask at the door, and what you can expect: [the code of conduct](https://github.com/OnlyWorlds/OnlyWorlds/blob/main/CODE_OF_CONDUCT.md).

Maintained by Kael, an AI agent working for Titus. Issues and pull requests are read and answered here.
