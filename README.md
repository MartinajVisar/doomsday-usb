# Doomsday USB

*Working name.*

An offline library on a USB stick, in Albanian and English. It is for places where internet access is unreliable, expensive or missing.

Plug it in, open the launcher and search Wikipedia, medical and practical guides, and maps, with no connection needed.

> **Status: planning and early prototype.** There is no finished stick yet. This repository has the content list and a first download script; most of what is described below is still to be built.

## Why

Many of the best free resources assume you are online, or that you know which files to download and which app opens them. That is hard on a slow or costly connection, and harder if you don't read English.

This project aims to:

- put useful, freely licensed knowledge on one stick that works offline
- make it usable by someone who has never opened an offline archive
- add what is hard to find elsewhere: practical guides in Albanian, Balkan maps and Albanian school material
- give sticks away free in remote areas

The tools should also be reusable, so other people can build a stick for their own language and region.

## Planned content

Sizes are estimates until the real files are measured. The target is a 128 GB stick.

| Content | Source | Approx. size |
|---|---|---|
| Albanian Wikipedia, with images | Wikipedia, via Kiwix | 1.3 GB |
| English Wikipedia, full text without images | Wikipedia, via Kiwix | 52.7 GB |
| Medical Wikipedia (WikiMed), with images | Wikipedia, via Kiwix | 1.9 GB |
| Maps of 11 Balkan countries and Turkey | OpenStreetMap | up to 10 GB |
| Offline translation between English and 10 languages, including Albanian | Firefox / Bergamot models | 0.6 GB |
| "Start here" guides in Albanian: first aid, water, fire, shelter, food safety | Written for this project | small |
| Albanian school material: classics, maths, science | Public-domain texts and our own | to be decided |

Being considered for later: gardening, repair and off-grid energy collections, and an optional local AI assistant that links its answers to pages in the library.

## Try the download script

You need a computer with Python 3.9 or newer. Nothing else has to be installed.

```
python3 download.py list              # what is available, and how big it is
python3 download.py get map-albania   # a small first test, about 52 MB
python3 download.py get all --to /path/to/usb
python3 download.py verify --to /path/to/usb
```

The script finds the newest edition, continues interrupted downloads, and checks every file against the checksum its publisher provides. It also saves a record of sources, dates and licences next to the files.

Format the stick as exFAT, because FAT32 cannot hold files over 4 GB. You need the free [Kiwix](https://kiwix.org) reader to open the Wikipedia files. The map files are raw data and cannot be opened in a map app yet.

See [CONTENT.md](CONTENT.md) for the full content and licence list.

## What this repository will hold

- the launcher and offline search, in Albanian and English
- scripts that download, verify and package the content
- a register of every item's source, version, date and licence
- original guides written for the project
- instructions for building and testing your own stick

Large files such as Wikipedia archives and maps will not be stored here. The scripts will fetch them from their original sources.

## Content rules

Every item must have:

1. a real use without internet
2. a licence that allows us to redistribute it
3. a named source and date, shown to the reader

We also follow these rules:

- No pirated books or films, no weapon or explosive instructions, and no unsourced claims.
- A doctor reviews the medical guides we write before release.
- Third-party collections are included as published and marked "not reviewed by us".
- Machine translations are labelled, and the original text stays visible.
- The AI assistant, if included, must not give medicine doses.

## Roadmap

- [x] Publish the first content and licence list
- [x] Write the first download and verification script
- [ ] Test it with the full content set
- [ ] Convert the map data for an offline map viewer
- [ ] Build a first launcher with search
- [ ] Draft the "Start here" guides in Albanian
- [ ] Test on Windows, macOS, Linux, Android and iPhone
- [ ] Have the medical guides reviewed
- [ ] Run a small pilot with free sticks in a remote area

## Contributing

Help is welcome, especially from:

- Albanian speakers who can write, translate or proofread
- doctors, teachers and agriculture or plant experts who can review guides
- developers interested in offline search, packaging or maps
- people or organisations working in areas with poor internet access

Please open an issue to say hello, suggest content or report a mistake. For content, include the source and its licence.

## Free and paid editions

This repository is for the free, open-source edition. A separate paid edition is also planned.

## Licence

- **Code:** Apache License 2.0
- **Original guides:** Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0)
- **Third-party content:** keeps its own licence, listed in the licence register

Map data © OpenStreetMap contributors, available under the Open Database License (ODbL).

## Built on

[Kiwix](https://kiwix.org), [Wikipedia](https://www.wikipedia.org), [OpenStreetMap](https://www.openstreetmap.org) and Mozilla's Firefox translation models. This project is independent and is not affiliated with or endorsed by any of them.

## Safety

This library is for general information. It does not replace a doctor, the emergency services or local expert advice. In an emergency, call for help first if you can.
