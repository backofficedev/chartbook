# The tutorial's workflow: list the catalog, audit the paper, trace lineage, and build the catalog site
Output "/out/tutorial.mp4"
Output "/out/tutorial.webm"
Source "/tapes/_settings.tape"

Hide
Source "/tapes/_tutorial_store.tape"
Type `mkdir -p /work/tutorial && cp -r /repos/us-rates-outlook /repos/treasury-rate-forecasts /work/tutorial/ && chartbook trust /work/tutorial/us-rates-outlook > /dev/null && chartbook trust /work/tutorial/treasury-rate-forecasts > /dev/null && cd /work && export PS1='\[\e[38;5;75m\]tutorial\[\e[0m\] $ ' && clear` Enter
Sleep 1s
Show

Type "chartbook ls" Sleep 300ms Enter
Sleep 3s
Type "clear && chartbook audit --project-dir /work/tutorial/us-rates-outlook" Sleep 300ms Enter
Sleep 4s
Type "clear && chartbook lineage --project-dir /work/tutorial/treasury-rate-forecasts" Sleep 300ms Enter
Sleep 4s
Type "clear && chartbook catalog build" Sleep 300ms Enter
Wait+Screen@120s /catalog open/
Sleep 3s
