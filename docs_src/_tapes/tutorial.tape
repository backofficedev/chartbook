# The tutorial's workflow: list the catalog, audit the paper, trace lineage, and build the catalog site
Output "/out/tutorial.mp4"
Output "/out/tutorial.webm"
Source "/tapes/_settings.tape"

Hide
Source "/tapes/_tutorial_store.tape"
Type `git config --global safe.directory '*' && for r in us-treasury-curve treasury-rate-forecasts; do git config --global url./repos/$r.insteadOf https://github.com/backofficedev/$r; done; mkdir -p /work/tutorial && cp -r /repos/us-rates-outlook /repos/treasury-rate-forecasts /work/tutorial/ && chartbook trust /work/tutorial/us-rates-outlook > /dev/null && chartbook trust /work/tutorial/treasury-rate-forecasts > /dev/null && cd /work/tutorial/us-rates-outlook && chartbook lock inputs > /dev/null 2>&1 && chartbook export tex paper/chartbook-values.tex > /dev/null 2>&1 && export PS1='\[\e[38;5;75m\]tutorial\[\e[0m\] $ ' && clear` Enter
Sleep 20s
Show

Type "chartbook ls" Sleep 300ms Enter
Sleep 3s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "chartbook audit" Sleep 300ms Enter
Sleep 4s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "chartbook lineage" Sleep 300ms Enter
Sleep 4s
Hide
Type "clear" Enter
Sleep 300ms
Show
Type "chartbook catalog build" Sleep 300ms Enter
Wait+Screen@120s /catalog open/
Sleep 3s
