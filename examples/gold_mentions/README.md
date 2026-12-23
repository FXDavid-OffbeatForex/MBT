# Gold signals: loud days vs quiet days

Adds "how much was gold talked about that day" to your logged signals, so the
MBT report can show loud and quiet days side by side under **By Regime**.

- Your indicator logs its signals with `SignalLogger.mqh`, as usual.
- `tag_signals.py` - labels the gold rows of the signals file. MT5 indicators
  cannot make web requests, so this runs outside the terminal.

Daily mention counts come from the
[AssetFeed API](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=MBT). You need your own
API key. The script uses only the Python
standard library.

## Use it

1. Run your indicator on gold (for example `run_indicator` on XAUUSD H1, or
   attach it to a chart), so that it writes the signals file.
2. Label the signals file it wrote:

   ```bash
   export ASSETFEED_API_KEY=your_key      # PowerShell: $env:ASSETFEED_API_KEY="your_key"
   python examples/gold_mentions/tag_signals.py "path/to/signals.csv"
   ```

3. Set `signal_file` in `config.yaml` to the full path of the new
   `signals_mentions.csv`, restart the MCP server, and run `backtest`.

Your original file is not changed. Rows for symbols that do not start with
`XAU` or `GOLD` keep their regime as it was.

## The labels

| Label | Meaning |
| --- | --- |
| `loud` | more mentions than the median of nearby days of the same kind |
| `quiet` | at or below that median |
| `unrated` | fewer than three comparable days to judge by |
| `no data` | no mention count for that day |

Weekdays are compared only with weekdays, weekends only with weekends, using
days up to a week either side. The raw count is kept in a `gold_mentions`
column, which MBT ignores. A regime your indicator already logs is kept, as in
`TRENDING / loud`.

## Keep in mind

- The script asks for the latest 7 days, and the newest of them can be a day or
  two behind. To ask for more, set `ASSETFEED_DAYS` to 14, 30, 90, 180 or 365;
  how far back you can go depends on your AssetFeed plan.
- Signals outside the days it has are `no data`. It remembers what
  it fetched in `gold_daily_mentions.csv` next to your signals file, so running
  it regularly builds up a longer history.
- The count is for the whole day (UTC), so it includes talk that happened after
  the signal. Use it to look back at results, not as an entry filter.
- Signal times are your broker's server time; around midnight a signal can fall
  on a neighbouring UTC day.
- A week or two of signals is a very small sample.
- A label can change on a later run, as more neighbouring days arrive.
