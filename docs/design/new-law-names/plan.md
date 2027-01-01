# Name the newly loaded laws in a question

## Why
"Law on a date" shows the article that a question names ("art. 118 KC"). The income tax act,
the act on foreigners and the equal treatment act are loaded now, but a question cannot name
them.

## Change
Add three entries to `_CODES` in `src/core/law_versions/named.py`. The three new names are
titles made of ordinary words, so they get two stricter rules. Other codes behave as before.

- "and" after the title may only be followed by another article with its number. Otherwise it
  may continue the title ("foreigners and stateless persons").
- A title before its number needs all the text before it to be neutral and without digits
  ("Act amending the act on foreigners, art. 5" gives nothing).

| Law | Names accepted (PL, EN, UK) |
| --- | --- |
| DU/1991/350 income tax | ustawa o PIT, ustawa PIT, ustawa o podatku dochodowym od osób fizycznych, updof, u.p.d.o.f.; PIT act, PIT law, act on PIT, personal income tax act, personal income tax law, act on personal income tax; закон про ПДФО, закон про податок на доходи фізичних осіб |
| DU/2013/1650 foreigners | ustawa o cudzoziemcach; act on foreigners, foreigners act, law on foreigners, aliens act; закон про іноземців |
| DU/2010/1700 equal treatment | ustawa o równym traktowaniu, ustawa o wdrożeniu niektórych przepisów Unii Europejskiej w zakresie równego traktowania; equal treatment act, act on equal treatment; закон про рівне ставлення, закон про рівне поводження |

- Nouns are matched in their real case forms only (`ustaw(a|y|ie|ę|ą)`, `закон(у|і|ом)?`), so
  "законопроект" (a bill) does not match.
- A bare "PIT" is not a name: it is also the tax and the yearly return.
- The Tax Ordinance already has a name and is not loaded, so nothing changes for it.

## Tests first
In `tests/unit/core/law_versions/test_named.py`: each law in the three languages, after and
before the number; and doubt cases (amending act, bill, another country, an older act by year,
corporate income tax, another act on foreigners).
