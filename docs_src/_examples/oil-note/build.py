from datetime import date

from chartbook import claims

first, last = 70.0, 80.5  # your own calculation goes here

claims.write("price_rise", {
    "rise": claims.val((last / first - 1) * 100, unit="pct"),
    "as_of": date(2024, 2, 29),
})
