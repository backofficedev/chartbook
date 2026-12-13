"""Write the claim `curve_at_end`: where the yield curve stood on the last day of the sample.

A claim keeps a few numbers in git, as plain text, so that a note or a
paper can cite them and have them checked. This script computes the
numbers from the Fed yield curve and writes them with `claims.write`,
to the file `data_path` names in chartbook.toml:

    [claims.curve_at_end]
    data_path = "./claims/curve_at_end.toml"

The file is committed. When the data changes, so does the file, and git
shows the new numbers in a diff.
"""

import pandas as pd

from chartbook import claims, data

curve = pd.read_parquet(data.path("fed_yield_curve")).sort_index()
last = curve[["SVENY02", "SVENY10"]].dropna().iloc[-1]
as_of = curve[["SVENY02", "SVENY10"]].dropna().index[-1].date()

# Rounded, so that the same data writes the same file on any machine
ten_year = round(float(last["SVENY10"]), 4)
two_year = round(float(last["SVENY02"]), 4)

claims.write(
    "curve_at_end",
    {
        "as_of": as_of,
        "ten_year": claims.val(ten_year, unit="pct"),
        "two_year": claims.val(two_year, unit="pct"),
        "slope_10y_2y": claims.val(round(ten_year - two_year, 4), unit="pp"),
    },
)
print(f"Wrote claim curve_at_end, as of {as_of}: {claims.path('curve_at_end')}")
