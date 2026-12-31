import numpy as np
import pandas as pd

# Made-up prices, where yours would read a file and clean it
n = np.arange(60)
prices = pd.DataFrame({
    "date": pd.date_range("2024-01-02", periods=60),
    "price": 70 + n / 6 + 2 * np.sin(n / 4),
})
prices.to_parquet("prices.parquet")
