- **[webapp] An import counts what a file holds before it builds anything,
  and refuses a file with too much of any one kind, naming it (#1105,
  D289).** The limits on `data.json` (24 MB, 1,200,000 values) bound what
  reading it costs, not what the import then makes: 80,000 sessions of two
  fields each are 2 MB of file and took a worker past 900 MB, and all the
  import could say, once the memory was spent, was that the file "holds more
  than this server can read". Now every list an import makes rows from is
  counted first, and a file over a bound is refused before the campaign's own
  row exists: "This file has 80,000 sessions; the most taken in one import is
  5,000. Nothing was imported." The bounds are the owner's: 5,000 sessions,
  50,000 wiki pages, 500 members and 500,000 transcript lines, and of the
  same order for the smaller things (`app/services/import_bounds.py` has all
  of them, and `docs/OPERATIONS.md` lists them). The largest campaign in
  production has 21 sessions and 62 pages. The stop on the worker's memory
  stays as the backstop, and no longer fires for a file at the bounds:
  50,000 pages grow the worker's process by about 210 MB of the 400 MB it
  may, in half a minute.
  **A wiki of more than 32,767 pages could be neither imported nor saved
  to.** Reading a campaign's page names listed every page's id in one
  statement, and a statement takes 32,767 arguments, so an import of about
  44,000 pages ended in a 500. The names are now read by campaign.
  **A large import is much faster.** An import's pages had their links
  cleared one page at a time, each time looking through every row the import
  held: 10,000 pages took 103 seconds and 30,000 more than a quarter of an
  hour. 50,000 now take about 30 seconds. Sessions take their numbers in one
  statement, not one each (5,000 sessions: 12 seconds before, 4 now), and an
  import writes its rows a few thousand at a time, which is what brought
  50,000 pages inside the memory an import may use.
