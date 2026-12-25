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

The community scraper, extended: performers by URL, by account name and from their link, with the picture of the profile. One request at a time, and the first refusal of the site stops every request for 36 hours. For a performer, the links are cleaned and written one way (`twitter.com` becomes `x.com`, campaign endings are removed); those in the biography are added only under a name of the account, and the nicknames of creator sites become aliases. The search of a performer also takes the name of a file (`... Porn Gif by account RedGIFs`). For a performer, the links are cleaned and written one way (`twitter.com` becomes `x.com`, campaign endings are removed); those in the biography are added only under a name of the account, and the nicknames of creator sites become aliases. The search of a performer also takes the name of a file (`... Porn Gif by account RedGIFs`). The settings are in `config.ini`, made at the first run.

## Redgifs by Tag

For files that a downloader named after the title of the page, without the ID: `Tag_Other_Tag_Porn_Gif_by_account___RedGIFs.mp4`. The community scraper needs the ID; this one reads the tags and the account in the name, and finds the video among those of the account.

Nothing to set and nothing else to install, not even `py_common`: only Python 3.10 or newer.

- **Scene by file:** a video is returned when it is the only one with the same tags, length (to 0.06 second) and size. Otherwise, as tags change on the site, the covers of the videos of the same length are compared with the first picture of the file, with the ffmpeg of Stash, and only the same picture counts. This also finds the files named after an account without tags (`account_s_Porn_GIF_Collections`). When nothing is returned, the log of Stash says why.
- **Several videos fit:** Stash takes only one answer from **Scrape with**, so nothing is filled in. Search with this scraper then (**Scrape query** of the scene, or Tagger): those that fit the file come first, marked `FITS`, with their picture and date.
- **Scene by name (Tagger search):** lists the videos of the account with these tags, with their length and size, to choose from.
- An account that posts the same video again has several IDs for it: one that is older than the file is preferred, else a later one is taken.
- **What is filled in:** URL, date, tags, picture, studio, and the title and description when the creator wrote them. The performer is the account, with its picture, links, aliases and description: Stash writes them when you create the performer. The Tagger shows them before.
- One request every four seconds: about 10 seconds for a file, more for an account with thousands of videos. A small account is read once for all its files. The first refusal of the site stops every request for 36 hours, for the scraper Redgifs beside it too.
- A video deleted from the site cannot be found.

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

Babepedia, Redgifs and Redgifs by Tag come from [CommunityScrapers](https://github.com/stashapp/CommunityScrapers) and stay under its licence, the GNU AGPL v3 (`LICENSE` in their folder).
