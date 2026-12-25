# fixed-scrappers

Stash scrapers that are repaired or missing from [CommunityScrapers](https://github.com/stashapp/CommunityScrapers), in the same format.

## Install

Copy the folder of a scraper into the `scrapers` folder of Stash, next to `py_common` (package `py_common` of CommunityScrapers), then **Scrape with… > Reload scrapers**. Python 3.10 or newer with `requests` is needed.

The folder `stable/` is a package source for Stash (**Settings > Metadata providers > Available scrapers > Add source**, address of `stable/index.yml`). Stash must be able to read that address without signing in. After a change: `python build_index.py`, then commit `stable/` too.

## VPN

Depending on your country, a VPN may be needed: some sites, such as PornHub and Eporner (their scrapers are in CommunityScrapers), block visitors or ask for an identity check there. Python scrapers follow the `HTTPS_PROXY` environment variable of Stash. The scrapers of this repository have worked without a VPN so far.

## Babepedia

The community scraper, with one repair: a performer whose measurements are incomplete on the site no longer stops with an error, they are written as the site gives them.

## Redgifs

The community scraper, extended: performers by URL, by account name and from their link, with pictures to choose from. One request at a time, and the first refusal of the site stops every request for 36 hours. The settings are in `config.ini`, made at the first run; the faces from a Face Gallery server are optional and off by default.

## JacquieEtMichelElite

Site: jacquieetmichelelite.com, movies and performers.

| Entry | Reads |
| --- | --- |
| Scene by file, by name (Tagger search) and by URL | title, code, date, director, studio, synopsis, the full cast, tags, picture, group |
| Performer by name and by URL | name, picture, biography |
| Group by URL | name, date, duration, director, studio, synopsis, cover |

Limits:

- by file, only an exact title counts (accents, spaces and punctuation aside); use the search for the others;
- the site gives no gender, birth date or country, its performer pictures are 201 pixels wide and it has few tags, in French;
- the site has no search: names are compared with its sitemap, kept a week in `sitemap-cache.json`;
- one request every half second, so a scene of ten people takes 5 to 10 seconds.

## Licence

Babepedia and Redgifs come from [CommunityScrapers](https://github.com/stashapp/CommunityScrapers) and stay under its licence, the GNU AGPL v3 (`LICENSE` in their folder).
