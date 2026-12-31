# What an agent runs: what is there, what it is, then build on it and check where it came from
Output "/out/agent.mp4"
Output "/out/agent.webm"
Source "/tapes/_settings.tape"

Hide
Source "/tapes/_tutorial_store.tape"
Type `cp -r /src /work/my-pipeline && cd /work/my-pipeline && git init -q && export PS1='\[\e[38;5;75m\]my-pipeline\[\e[0m\] $ ' && clear` Enter
Sleep 1s
Show

Type `chartbook ls --json | jq -c '[.result[] | arrays[]][0:8][] | {kind, id}'` Sleep 300ms Enter
Sleep 3s
Type "chartbook get-docs treasury_rate_forecasts:model/rate_forecast" Sleep 300ms Enter
Sleep 4s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "chartbook add backofficedev/us_treasury_curve" Sleep 300ms Enter
Wait+Screen@60s /Added to/
Sleep 2.5s
Type "chartbook lineage" Sleep 300ms Enter
Sleep 4s
