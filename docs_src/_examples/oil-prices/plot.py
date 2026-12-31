import matplotlib.pyplot as plt
import pandas as pd

prices = pd.read_parquet("prices.parquet")
fig, ax = plt.subplots(figsize=(8, 4))
ax.plot(prices["date"], prices["price"])
ax.set_ylabel("Dollars per barrel")
fig.autofmt_xdate()
fig.savefig("oil.png", dpi=150)
