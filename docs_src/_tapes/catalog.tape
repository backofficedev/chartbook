# The homepage's: what is in the catalog, search, what one dataset is, and the data in Python
Output "/out/catalog.mp4"
Output "/out/catalog.webm"
Source "/tapes/_settings.tape"
Set Width 1180
Set Height 760

Hide
Source "/tapes/_tutorial_store.tape"
Type `export PS1='\[\e[38;5;75m\]~\[\e[0m\] $ ' && clear` Enter
Sleep 1s
Show

Type "chartbook ls dataframes" Sleep 300ms Enter
Sleep 2.5s
Type `chartbook search "yield" --limit 5` Sleep 300ms Enter
Sleep 3s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "chartbook get-docs treasury_rate_forecasts:model/rate_forecast" Sleep 300ms Enter
Sleep 5s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "python" Sleep 300ms Enter
Wait+Screen@30s />>>/
Type "from chartbook import data" Enter
Sleep 800ms
Type `data.load("us_macro_indicators:fred").tail(5).collect()` Sleep 300ms Enter
Sleep 5s
